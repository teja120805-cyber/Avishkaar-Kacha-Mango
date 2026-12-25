/*
  SolarFleet string monitor, Cirkit Designer simulation: JURY VERSION, BOARD 1 = inverter
  ---------------------------------------------------------------------------------------
  Board in Cirkit Designer: ESP32 (DevKitC V4).

  Each of the six solar strings has its own slider (potentiometer) placed next to
  its solar panel on the canvas. Slider at the top = clean, healthy string.
  Drag one down = that string gets dirty or shaded. Drag it to the bottom = the
  string is cut (open circuit, like a blown fuse). The CLOUD button dims all six
  together for 20 s, which must NOT raise an alarm.

  The solar panel parts on the canvas are drawings: Cirkit's solar panel part has
  no simulation behaviour, so the sliders carry each string's "health" into the code.

  Wiring (see the guide for the full table):
    GPIO17 (TX2)  ->  ESP32-S3 GPIO18 (RX)
    GPIO16 (RX2)  <-  ESP32-S3 GPIO17 (TX)
    GND           ->  ESP32-S3 GND
    GPIO32, 33, 34, 35, 36 (VP), 39 (VN) <- slider wipers for strings 1..6 (slider ends on 3V3 and GND)
    GPIO15        ->  push button -> GND          (CLOUD)
    GPIO2         ->  220 ohm -> red LED -> GND   (lit while any slider is below 85 %)

  The Modbus register map is the same as the real demo firmware, and the string
  health is NOT sent over Modbus: the gateway has to find the bad string itself.
*/
#include <Arduino.h>

#define NUM_STRINGS 6
#define SLAVE_ID    1
#define MB_BAUD     9600
#define MB_RX_PIN   16
#define MB_TX_PIN   17
#define BTN_CLOUD   15
#define LED_FAULT   2
const uint8_t STRING_POT[6] = {32, 33, 34, 35, 36, 39};
#define NREG        32

HardwareSerial MB(2);
uint16_t regs[NREG];

float health[NUM_STRINGS] = {1, 1, 1, 1, 1, 1};   // from the sliders, 0..1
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

void readSliders() {
  for (int k = 0; k < NUM_STRINGS; k++) {
    float h = analogRead(STRING_POT[k]) / 4095.0f;
    health[k] = h > 0.97f ? 1.0f : h;           // top 3 % of travel counts as fully clean
  }
}

void simulate() {
  static uint16_t beat = 0;
  uint32_t now = millis();
  float t = now / 1000.0f;
  float irr = 860.0f + 60.0f * sinf(t / 90.0f) + frand(8);
  if (now < cloudUntil) {
    float x = (float)(now - cloudStart) / (float)(cloudUntil - cloudStart);
    irr *= 1.0f - 0.55f * sinf(x * PI);
  }
  float temp = 38.0f + irr / 100.0f;
  float totalP = 0;
  readSliders();
  for (int k = 0; k < NUM_STRINGS; k++) {
    float i = 9.2f * irr / 1000.0f * mismatch[k] * health[k] * (1.0f + frand(0.01f));
    float v = 385.0f - (temp - 25.0f) * 0.9f + frand(1.5f);
    if (health[k] < 0.05f) { i = 0.0f; v = 452.0f + frand(1.0f); }   // cut string: no current, voltage at Voc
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

bool anyFault() { for (int k = 0; k < NUM_STRINGS; k++) if (health[k] < 0.85f) return true; return false; }

void startCloud() { cloudStart = millis(); cloudUntil = cloudStart + 20000; Serial.println("# INVERTER: cloud passing for 20 s"); }

void pollButton() {
  static bool wasDown = false;
  bool down = digitalRead(BTN_CLOUD) == LOW;
  if (down && !wasDown) startCloud();
  wasDown = down;
}

void setup() {
  Serial.begin(115200);
  MB.begin(MB_BAUD, SERIAL_8N1, MB_RX_PIN, MB_TX_PIN);
  pinMode(BTN_CLOUD, INPUT_PULLUP);
  pinMode(LED_FAULT, OUTPUT);
  randomSeed(esp_random());
  simulate();
  Serial.println("# INVERTER ready: Modbus slave 1 on GPIO16/17 at 9600");
}

void loop() {
  static uint32_t lastSim = 0, lastPrint = 0;
  pollModbus();
  pollButton();
  if (millis() - lastSim >= 1000) { lastSim = millis(); simulate(); }
  if (millis() - lastPrint >= 5000) {          // short heartbeat so you can see this board is alive
    lastPrint = millis();
    Serial.printf("# INVERTER: sun %u W/m2, %u W total, sliders", regs[2], regs[4]);
    for (int k = 0; k < NUM_STRINGS; k++) Serial.printf(" %d%%", (int)(health[k] * 100));
    Serial.println();
  }
  digitalWrite(LED_FAULT, anyFault() ? HIGH : LOW);
}
