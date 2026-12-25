/*
  SolarFleet demo: string inverter box (ESP32 WROOM / ESP32 DevKit)
  ----------------------------------------------------------------------
  Pretends to be a 6-string solar inverter. It answers Modbus RTU requests
  (slave id 1, function 03 or 04) on UART2, and also prints one JSON line per
  second on USB so it can be plugged straight into the Raspberry Pi as a fallback.

  No libraries needed. Board: "ESP32 Dev Module". Works on arduino-esp32 2.x and 3.x.

  Wiring to the ESP32-S3 gateway (short bench link, no MAX485):
    WROOM GPIO17 (TX2)  ->  S3 GPIO18 (RX)
    WROOM GPIO16 (RX2)  <-  S3 GPIO17 (TX)
    WROOM GND           ->  S3 GND
  Hardware inputs and outputs (see the build guide for full wiring):
    String LEDs S1..S6 : GPIO25, 26, 27, 14, 32, 33 (long leg to GPIO, short leg via resistor to GND).
                         Brightness follows each string's current.
    FSR "shade panel 3": 3V3 -> FSR -> GPIO34, and 10k from GPIO34 to GND. Harder press = more shade on S3.
    Touch sensor       : VCC 3V3, GND, SIG -> GPIO35. A tap starts a 20 s cloud.
    Button A "Weaken"  : GPIO4 -> button -> GND. Weakens the next string.
    Button B "Break"   : GPIO13 -> button -> GND. Opens the selected string (S5 if none); press again to heal all.
  LED on GPIO2 (on-board on most WROOM dev boards) lights while any fault is active.

  REAL PANELS: set NUM_PANELS to 1 or 2 (default).
    1 panel : string 1 is the real panel (GPIO36). Strings 2-6 are simulated at a steady light level,
              so shading the panel makes string 1 stand out. Tie unused GPIO39 to GND.
    2 panels: strings 1 and 2 are real (GPIO36, GPIO39); strings 3-6 follow the brighter panel.
    Each panel: load resistor across + and -, panel - to GND, and a divider from panel + :
    panel + -> 100k -> GPIO36 (panel 1) or GPIO39 (panel 2), and two 100k in parallel (50k) from that GPIO to GND.
    (50k / 150k = 1/3, so 7.5 V on the panel = 2.5 V on the pin). Load: 4.7k across the panel (460 ohm under a bright lamp).
    See the build guide for the load resistor.
    Strings 3-6 stay simulated and follow the brighter panel, so shading one panel stands out
    as a weak string and covering both looks like a cloud. Readings are scaled up to inverter-size
    amps and calibrated at start-up (tell the judges).
    Turn on with USE_REAL_PANELS 1 below, or type p in Serial Monitor. Type cal to recalibrate.

  BUTTON (BOOT or GPIO15):
    short press  -> weaken the next string (S1, S2 ... S6, then back to all healthy)
    hold 1 s     -> a cloud passes for 20 s (all strings drop together, should NOT alarm)
    hold 3 s     -> open-circuit the current string (0 A, like a blown fuse)

  USB serial commands (115200 baud, Arduino Serial Monitor, newline):
    w3 = weaken string 3     o3 = open string 3     c = cloud     n = all healthy

  Modbus holding registers (all uint16):
    0  status            1 = running
    1  number of strings
    2  irradiance W/m2   (simulated site sensor)
    3  module temp x10 C
    4  total DC power W
    5  heartbeat counter
    10 + 2k  string k+1 voltage x10 V
    11 + 2k  string k+1 current x100 A
  The injected fault is NOT exposed over Modbus: the Pi has to find it on its own.
*/
#include <Arduino.h>

#define NUM_STRINGS 6
#define SLAVE_ID    1
#define MB_BAUD     9600
#define MB_RX_PIN   16
#define MB_TX_PIN   17
#define BTN_BOOT    0
#define BTN_EXT     15       // optional extra button, same job as BOOT
#define BTN_WEAKEN  4
#define BTN_BREAK   13
#define FSR_PIN     34
#define TOUCH_PIN   35
#define LED_PIN     2
// String LEDs S1..S6. S4 (GPIO14) and S6 (GPIO33) are optional: leave them unwired if you have no LED.
const int STRING_LED[6] = {25, 26, 27, 14, 32, 33};

#define USE_REAL_PANELS 1    // 1 = strings 1 and 2 come from real panels on GPIO36 / GPIO39
#define PANEL1_PIN  36
#define PANEL2_PIN  39
#define NUM_PANELS  2        // 1 = one real panel (string 1), 2 = two real panels (strings 1 and 2)
#define DIVIDER     3.0f     // 100k top / 50k bottom (two 100k in parallel): panel volts = pin volts x 3
bool realPanels = USE_REAL_PANELS;
float panelV[2] = {0, 0};    // volts across each panel's load resistor (smoothed)
float panelRef[2] = {0, 0};  // "full light" reference, learned at start-up and from the brightest reading
bool panelOk[2] = {false, false};  // calibrated with enough signal; until then that string is simulated
#define FSR_STRING  3        // the FSR shades this string
float fsrShade = 0;          // 0..0.75, set from the FSR
#define NREG        32
#define INVERTER_ID "INV-01"

HardwareSerial MB(2);
uint16_t regs[NREG];

// fault state
int  faultString = 0;      // 0 = none, 1..NUM_STRINGS
bool faultOpen   = false;  // false = weak (about -40%), true = open circuit
uint32_t cloudStart = 0, cloudUntil = 0;
float mismatch[NUM_STRINGS] = {1.00f, 0.985f, 1.012f, 0.995f, 1.006f, 0.978f};  // small natural differences

// ------------------------------------------------------------ Modbus CRC
uint16_t crc16(const uint8_t* buf, int len) {
  uint16_t crc = 0xFFFF;
  for (int i = 0; i < len; i++) {
    crc ^= buf[i];
    for (int b = 0; b < 8; b++) crc = (crc & 1) ? (crc >> 1) ^ 0xA001 : crc >> 1;
  }
  return crc;
}

void mbSend(uint8_t* buf, int len) {
  uint16_t c = crc16(buf, len);
  buf[len] = c & 0xFF; buf[len + 1] = c >> 8;
  MB.write(buf, len + 2);
  MB.flush();
}

void mbException(uint8_t fn, uint8_t code) {
  uint8_t r[5] = {SLAVE_ID, (uint8_t)(fn | 0x80), code};
  mbSend(r, 3);
}

void handleFrame(uint8_t* f, int n) {
  if (n < 8 || f[0] != SLAVE_ID) return;
  if (crc16(f, n - 2) != (uint16_t)(f[n - 2] | (f[n - 1] << 8))) return;  // bad CRC: stay silent, like a real slave
  uint8_t fn = f[1];
  if (fn != 3 && fn != 4) { mbException(fn, 1); return; }
  uint16_t start = (f[2] << 8) | f[3], qty = (f[4] << 8) | f[5];
  if (qty == 0 || qty > 60 || start + qty > NREG) { mbException(fn, 2); return; }
  uint8_t r[3 + 2 * 60 + 2];
  r[0] = SLAVE_ID; r[1] = fn; r[2] = qty * 2;
  for (int i = 0; i < qty; i++) { r[3 + 2 * i] = regs[start + i] >> 8; r[4 + 2 * i] = regs[start + i] & 0xFF; }
  mbSend(r, 3 + 2 * qty);
}

void pollModbus() {
  static uint8_t buf[64];
  static int n = 0;
  static uint32_t lastByte = 0;
  while (MB.available()) {
    if (n < (int)sizeof(buf)) buf[n++] = MB.read(); else MB.read();
    lastByte = micros();
  }
  // a gap of more than 3.5 characters ends a frame (about 4 ms at 9600 baud)
  if (n > 0 && micros() - lastByte > 5000) { handleFrame(buf, n); n = 0; }
}

// ------------------------------------------------------------ simulation
float frand(float a) { return ((float)random(-1000, 1001) / 1000.0f) * a; }

void simulate() {
  static uint16_t beat = 0;
  uint32_t now = millis();
  float t = now / 1000.0f;
  float cloud = 1.0f;
  if (now < cloudUntil) {                       // cloud: smooth dip down to about 45 %
    float x = (float)(now - cloudStart) / (float)(cloudUntil - cloudStart);
    cloud = 1.0f - 0.55f * sinf(x * PI);
  }
  float panelIrr[2] = {0, 0};
  float irr;
  if (realPanels) {
    for (int p = 0; p < NUM_PANELS; p++) {
      float r = panelOk[p] ? panelV[p] / panelRef[p] : 1.0f;   // 1.0 = as bright as at calibration (unused panel: steady)
      if (r > 1.1f) r = 1.1f;
      panelIrr[p] = 900.0f * r * cloud;
    }
    if (NUM_PANELS == 2) irr = panelIrr[0] > panelIrr[1] ? panelIrr[0] : panelIrr[1];  // follow the brighter panel
    else irr = (860.0f + frand(8)) * cloud;                             // one panel: steady simulated light
  } else {
    irr = (860.0f + 60.0f * sinf(t / 90.0f) + frand(8)) * cloud;
  }
  float temp = 38.0f + irr / 100.0f;
  float totalP = 0;
  for (int k = 0; k < NUM_STRINGS; k++) {
    float i = 9.2f * irr / 1000.0f * mismatch[k] * (1.0f + frand(0.01f));
    if (realPanels && k < NUM_PANELS) i = 9.2f * panelIrr[k] / 1000.0f;   // real panel, scaled to inverter-size amps
    float v = 385.0f - (temp - 25.0f) * 0.9f + frand(1.5f);
    if (k + 1 == FSR_STRING) i *= 1.0f - fsrShade;               // judge pressing the FSR = shade on this string
    if (faultString == k + 1) {
      if (faultOpen) { i = 0.0f; v = 452.0f + frand(1.0f); }      // open circuit: no current, voltage rises to Voc
      else           { i *= 0.58f; v *= 0.97f; }                  // shading / soiling / failed bypass diodes
    }
    regs[10 + 2 * k] = (uint16_t)(v * 10.0f);
    regs[11 + 2 * k] = (uint16_t)(i * 100.0f);
    totalP += v * i;
  }
  regs[0] = 1;
  regs[1] = NUM_STRINGS;
  regs[2] = (uint16_t)irr;
  regs[3] = (uint16_t)(temp * 10.0f);
  regs[4] = (uint16_t)totalP;
  regs[5] = ++beat;
}

void printJson() {
  // Same line format as the S3 gateway, so the Pi can read either board.
  Serial.printf("{\"src\":\"wroom\",\"inv\":\"%s\",\"seq\":%u,\"status\":%u,\"irr\":%u,\"temp\":%.1f,\"v\":[",
                INVERTER_ID, regs[5], regs[0], regs[2], regs[3] / 10.0f);
  for (int k = 0; k < NUM_STRINGS; k++) Serial.printf("%s%.1f", k ? "," : "", regs[10 + 2 * k] / 10.0f);
  Serial.print("],\"i\":[");
  for (int k = 0; k < NUM_STRINGS; k++) Serial.printf("%s%.2f", k ? "," : "", regs[11 + 2 * k] / 100.0f);
  Serial.println("]}");
}

void startCloud();
void calibratePanels();
void printPanels();
void describe();

void updateLeds() {
  // LED brightness follows each string's current (9.2 A at full sun = full brightness)
  for (int k = 0; k < NUM_STRINGS && k < 6; k++) {
    if (STRING_LED[k] < 0) continue;
    float a = regs[11 + 2 * k] / 100.0f;
    int duty = (int)(a / 9.2f * 255.0f);
    if (duty > 255) duty = 255;
    if (duty < 0) duty = 0;
    analogWrite(STRING_LED[k], duty);
  }
}

// A panel is only used once it has been calibrated with enough signal. Until then its string
// is simulated like the others (so the demo still runs) and Serial says why.
#define PANEL_MIN_V   0.8f   // panel volts needed to calibrate (0.25 V on the pin)
#define ADC_FLOOR_RAW 40     // raw ADC counts this low are the ADC's floor, not a real voltage

float readPanelVolts(int pin) {
  uint32_t mv = 0, raw = 0;
  for (int n = 0; n < 16; n++) { raw += analogRead(pin); mv += analogReadMilliVolts(pin); }
  // analogReadMilliVolts never returns below ~140 mV at 11 dB, even with 0 V on the pin
  if (raw / 16 <= ADC_FLOOR_RAW) return 0.0f;
  return mv / 16.0f / 1000.0f * DIVIDER;
}

void readPanels() {
  const int pins[2] = {PANEL1_PIN, PANEL2_PIN};
  for (int p = 0; p < NUM_PANELS; p++) {
    float v = readPanelVolts(pins[p]);
    panelV[p] += 0.3f * (v - panelV[p]);
    if (!panelOk[p]) {
      // a panel that was too dark starts being used on its own once it has had enough light for 3 s
      static uint16_t brightFor[2] = {0, 0};
      brightFor[p] = panelV[p] >= PANEL_MIN_V * 1.1f ? brightFor[p] + 1 : 0;
      if (brightFor[p] >= 60 && realPanels) {   // 60 x 50 ms
        panelOk[p] = true; panelRef[p] = panelV[p]; brightFor[p] = 0;
        Serial.printf("# panel %d now has enough light: calibrated %.2f V = 100%%\n", p + 1, panelRef[p]);
      }
      continue;
    }
    // the reference follows the brightest reading, and slowly forgets it (about 6 % a minute)
    panelRef[p] *= 0.99995f;
    if (panelV[p] > panelRef[p]) panelRef[p] = panelV[p];
  }
}

void printPanels() {
  for (int p = 0; p < NUM_PANELS; p++) {
    if (panelOk[p])
      Serial.printf("%s P%d %.2f V (%d%%)", p ? "," : "# panel:", p + 1, panelV[p], (int)(100 * panelV[p] / panelRef[p]));
    else
      Serial.printf("%s P%d %.2f V (NOT USED: below %.1f V, string %d simulated)", p ? "," : "# panel:", p + 1,
                    panelV[p], PANEL_MIN_V, p + 1);
  }
  Serial.println();
}

void calibratePanels() {
  for (int n = 0; n < 20; n++) { panelOk[0] = panelOk[1] = false; readPanels(); delay(20); }
  for (int p = 0; p < NUM_PANELS; p++) {
    if (panelV[p] >= PANEL_MIN_V) {
      panelOk[p] = true;
      panelRef[p] = panelV[p];
      Serial.printf("# panel %d calibrated: %.2f V = 100%%\n", p + 1, panelRef[p]);
    } else {
      panelOk[p] = false;
      Serial.printf("# panel %d NOT USED: reads %.2f V, needs at least %.1f V. %s\n", p + 1, panelV[p], PANEL_MIN_V,
                    panelV[p] < 0.05f ? "Check its wiring (panel - to GND, 100k to the pin, two 100k to GND)."
                                      : "Too dark: add light (or use the 4.7k load if a 460 ohm is fitted), then type cal.");
    }
  }
}

void pollSensors() {
  if (realPanels) readPanels();
  // FSR: about 0 with no press, rises to ~3000 when pressed hard (with the 10k divider)
  int raw = analogRead(FSR_PIN);
  float target = raw < 250 ? 0.0f : (raw - 250) / 2800.0f;
  if (target > 1.0f) target = 1.0f;
  target *= 0.75f;
  fsrShade += 0.3f * (target - fsrShade);                       // smooth it a little
  // touch module output goes HIGH while touched: start a cloud on the rising edge
  static bool lastTouch = false;
  bool touch = digitalRead(TOUCH_PIN) == HIGH;
  if (touch && !lastTouch) startCloud();
  lastTouch = touch;
  // buttons A and B (active low, internal pull-ups)
  static bool lastA = true, lastB = true;
  static uint32_t tA = 0, tB = 0;
  bool a = digitalRead(BTN_WEAKEN), b = digitalRead(BTN_BREAK);
  uint32_t now = millis();
  if (!a && lastA && now - tA > 200) {
    tA = now; faultOpen = false; faultString = (faultString + 1) % (NUM_STRINGS + 1); describe();
  }
  if (!b && lastB && now - tB > 200) {
    tB = now;
    if (faultOpen) { faultString = 0; faultOpen = false; }
    else { if (faultString == 0) faultString = 5; faultOpen = true; }
    describe();
  }
  lastA = a; lastB = b;
}

void describe() {
  if (faultString == 0) Serial.println("# all strings healthy");
  else Serial.printf("# string %d %s\n", faultString, faultOpen ? "OPEN (0 A)" : "WEAK (-42%)");
  if (realPanels) printPanels();
  if (fsrShade > 0.05f) Serial.printf("# FSR shading string %d by %d%%\n", FSR_STRING, (int)(fsrShade * 100));
}

void startCloud() { cloudStart = millis(); cloudUntil = cloudStart + 20000; Serial.println("# cloud passing for 20 s"); }

// ------------------------------------------------------------ inputs
void pollButton() {
  static bool wasDown = false;
  static uint32_t downAt = 0;
  bool down = digitalRead(BTN_BOOT) == LOW || digitalRead(BTN_EXT) == LOW;
  uint32_t now = millis();
  if (down && !wasDown) downAt = now;
  if (!down && wasDown && now - downAt > 30) {          // released: decide by how long it was held
    uint32_t held = now - downAt;
    if (held >= 3000) { if (faultString == 0) faultString = 1; faultOpen = true; describe(); }
    else if (held >= 1000) startCloud();
    else { faultOpen = false; faultString = (faultString + 1) % (NUM_STRINGS + 1); describe(); }
  }
  wasDown = down;
}

void pollUsbCommands() {
  static char line[16];
  static int n = 0;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      line[n] = 0;
      if (n > 0) {
        int s = atoi(line + 1);
        if (!strcmp(line, "cal")) calibratePanels();
        else if (line[0] == 'p') {
          realPanels = !realPanels;
          Serial.printf("# real panels %s\n", realPanels ? "ON (strings 1 and 2)" : "OFF (all simulated)");
          if (realPanels) calibratePanels();
        }
        else if (line[0] == 'n') { faultString = 0; faultOpen = false; describe(); }
        else if (line[0] == 'c') startCloud();
        else if ((line[0] == 'w' || line[0] == 'o') && s >= 1 && s <= NUM_STRINGS) {
          faultString = s; faultOpen = line[0] == 'o'; describe();
        }
      }
      n = 0;
    } else if (n < (int)sizeof(line) - 1) line[n++] = c;
  }
}

void setup() {
  Serial.begin(115200);
  MB.begin(MB_BAUD, SERIAL_8N1, MB_RX_PIN, MB_TX_PIN);
  pinMode(BTN_BOOT, INPUT_PULLUP);
  pinMode(BTN_EXT, INPUT_PULLUP);
  pinMode(BTN_WEAKEN, INPUT_PULLUP);
  pinMode(BTN_BREAK, INPUT_PULLUP);
  pinMode(TOUCH_PIN, INPUT);
  pinMode(LED_PIN, OUTPUT);
  for (int k = 0; k < 6; k++) if (STRING_LED[k] >= 0) pinMode(STRING_LED[k], OUTPUT);
  analogSetPinAttenuation(PANEL1_PIN, ADC_11db);
  analogSetPinAttenuation(PANEL2_PIN, ADC_11db);
  randomSeed(esp_random());
  simulate();
  if (realPanels) { delay(500); calibratePanels(); }
  Serial.println("# SolarFleet inverter simulator ready, Modbus slave 1 on GPIO16/17 at 9600");
}

void loop() {
  static uint32_t lastSim = 0;
  pollModbus();
  pollButton();
  pollUsbCommands();
  static uint32_t lastSense = 0;
  if (millis() - lastSense >= 50) { lastSense = millis(); pollSensors(); }
  if (millis() - lastSim >= 1000) {
    lastSim = millis();
    simulate();
    printJson();
    updateLeds();
    static uint8_t every = 0;
    if (realPanels && ++every % 3 == 0)
      printPanels();
  }
  digitalWrite(LED_PIN, (faultString || fsrShade > 0.1f) ? HIGH : LOW);
}
