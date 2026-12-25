/*
  SolarFleet string monitor, Cirkit Designer simulation: BOARD 1 = simulated inverter
  -----------------------------------------------------------------------------------
  Board in Cirkit Designer: ESP32 (DevKitC V4).

  Pretends to be a 6-string solar inverter and answers Modbus RTU requests
  (slave id 1, function 03 or 04) on UART2. Same register map as the real demo
  firmware (string-monitor-demo/firmware/inverter_sim_strings), plus a "sun"
  potentiometer so you can make clouds by dragging a slider in the simulator.

  Wiring (see the guide for the full table):
    GPIO17 (TX2)  ->  ESP32-S3 GPIO18 (RX)
    GPIO16 (RX2)  <-  ESP32-S3 GPIO17 (TX)
    GND           ->  ESP32-S3 GND
    GPIO15        ->  push button -> GND        (fault button)
    GPIO2         ->  220 ohm -> red LED -> GND (lit while a fault is injected)
    GPIO34        <-  potentiometer wiper (ends on 3V3 and GND) = sunlight

  FAULT BUTTON:
    short press  -> weaken the next string (S1, S2 ... S6, then all healthy again)
    hold 1 s     -> a cloud passes for 20 s (all strings drop together, must NOT alarm)
    hold 3 s     -> open-circuit the current string (0 A, like a blown fuse)

  Serial Monitor commands (115200, newline), if your simulator lets you type:
    w3 = weaken string 3     o3 = open string 3     c = cloud     n = all healthy

  Modbus holding registers (uint16):
    0 status (1 = running)   1 number of strings   2 irradiance W/m2
    3 module temp x10 C      4 total DC power W    5 heartbeat counter
    10 + 2k  string k+1 voltage x10 V
    11 + 2k  string k+1 current x100 A
  The injected fault is NOT sent over Modbus: the gateway has to find it itself.
*/
#include <Arduino.h>

#define NUM_STRINGS 6
#define SLAVE_ID    1
#define MB_BAUD     9600
#define MB_RX_PIN   16
#define MB_TX_PIN   17
#define BTN_FAULT   15
#define LED_FAULT   2
#define POT_SUN     34
#define USE_POT     1      // 0 if you leave the potentiometer out
#define NREG        32

HardwareSerial MB(2);
uint16_t regs[NREG];

int  faultString = 0;      // 0 = none, 1..NUM_STRINGS
bool faultOpen   = false;  // false = weak (about -42 %), true = open circuit
uint32_t cloudStart = 0, cloudUntil = 0;
float mismatch[NUM_STRINGS] = {1.00f, 0.985f, 1.012f, 0.995f, 1.006f, 0.978f};

// ------------------------------------------------------------ Modbus RTU slave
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
  if (crc16(f, n - 2) != (uint16_t)(f[n - 2] | (f[n - 1] << 8))) return;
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
  if (n > 0 && micros() - lastByte > 5000) { handleFrame(buf, n); n = 0; }  // 3.5-char gap ends a frame
}

// ------------------------------------------------------------ simulation
float frand(float a) { return ((float)random(-1000, 1001) / 1000.0f) * a; }

void simulate() {
  static uint16_t beat = 0;
  uint32_t now = millis();
  float t = now / 1000.0f;
  float irr = 860.0f + 60.0f * sinf(t / 90.0f) + frand(8);
#if USE_POT
  irr *= 0.15f + 0.85f * analogRead(POT_SUN) / 4095.0f;   // slider down = heavy cloud / dusk
#endif
  if (now < cloudUntil) {
    float x = (float)(now - cloudStart) / (float)(cloudUntil - cloudStart);
    irr *= 1.0f - 0.55f * sinf(x * PI);
  }
  float temp = 38.0f + irr / 100.0f;
  float totalP = 0;
  for (int k = 0; k < NUM_STRINGS; k++) {
    float i = 9.2f * irr / 1000.0f * mismatch[k] * (1.0f + frand(0.01f));
    float v = 385.0f - (temp - 25.0f) * 0.9f + frand(1.5f);
    if (faultString == k + 1) {
      if (faultOpen) { i = 0.0f; v = 452.0f + frand(1.0f); }
      else           { i *= 0.58f; v *= 0.97f; }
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

void describe() {
  if (faultString == 0) Serial.println("# INVERTER: all strings healthy");
  else Serial.printf("# INVERTER: string %d %s\n", faultString, faultOpen ? "OPEN (0 A)" : "WEAK (-42%)");
}

void startCloud() { cloudStart = millis(); cloudUntil = cloudStart + 20000; Serial.println("# INVERTER: cloud passing for 20 s"); }

// ------------------------------------------------------------ inputs
void pollButton() {
  static bool wasDown = false;
  static uint32_t downAt = 0;
  bool down = digitalRead(BTN_FAULT) == LOW;
  uint32_t now = millis();
  if (down && !wasDown) downAt = now;
  if (!down && wasDown && now - downAt > 30) {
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
        if (line[0] == 'n') { faultString = 0; faultOpen = false; describe(); }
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
  pinMode(BTN_FAULT, INPUT_PULLUP);
  pinMode(LED_FAULT, OUTPUT);
  randomSeed(esp_random());
  simulate();
  Serial.println("# INVERTER ready: Modbus slave 1 on GPIO16/17 at 9600");
}

void loop() {
  static uint32_t lastSim = 0, lastPrint = 0;
  pollModbus();
  pollButton();
  pollUsbCommands();
  if (millis() - lastSim >= 1000) { lastSim = millis(); simulate(); }
  if (millis() - lastPrint >= 5000) {          // short heartbeat so you can see this board is alive
    lastPrint = millis();
    Serial.printf("# INVERTER: sun %u W/m2, %u W total\n", regs[2], regs[4]);
  }
  digitalWrite(LED_FAULT, faultString ? HIGH : LOW);
}
