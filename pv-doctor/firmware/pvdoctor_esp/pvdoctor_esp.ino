/*
  PV Doctor - ESP32 (WROOM / DevKit) firmware

  TONIGHT (no purchases): a cardboard "model panel" with sensors that inject faults
  into the Pi's physics simulator. Solar readings are SIMULATED; the sensors are real.
    * HC-SR04 ultrasonic : hand over the panel = shade (closer = heavier)
    * Touch sensor        : tap = dust layer on / off
    * Push button 1       : loose connector on / off (series resistance)
    * Push button 2       : failed (shorted) bypass diode on / off
    * MPU6050             : panel tilt angle (wrong angle = less sun)
    * DHT11               : air temperature (hot panel = lower voltage)
    * OLED, green/red LED, piezo : verdict from the Pi
    * 28BYJ-48 stepper    : wiper that "cleans" the panel (clears the dust)
  LATER (with a real panel):
  * I-V SWEEP: a 2N2222A transistor is the electronic load. The ESP32's DAC (GPIO25)
    raises the base drive step by step, from "off" (open circuit) to "fully on" (near
    short circuit). At each step it reads panel voltage and current -> one I-V curve.
    Current comes from the emitter resistor (I = V_emitter / R_E), or from an INA219.
  * Sends the curve and the sensors to the Raspberry Pi over USB serial (JSON lines).
  * OLED shows Voc / Isc / Pmax after each sweep, and the Pi's diagnosis.
  * DHT11 air temperature, MPU6050 panel tilt, HC-SR04 (hand = shade in the simulator),
    LDR light level.
  * 28BYJ-48 stepper + ULN2003 board moves a wiper arm across the panel (CLEAN command).
  * BOOT button (GPIO0) = sweep without the Pi (handheld mode on the 3.7 V battery + TP4056).
  * Optional GSM SMS (SIM800L) if you have one.

  Commands from the Pi (one per line):
    SWEEP                 -> {"type":"curve","v":[..],"i":[..],"temp":..,"g":..}
    SHOW|line1|line2|line3 -> text on the OLED
    CLEAN or CLEAN|2      -> wiper passes, then {"type":"cleaned"}
    SMS|+91..|text        -> {"type":"sms","ok":..}
    PING / GSM

  Board: "ESP32 Dev Module" (the WROOM board). Needs ESP32 Arduino core 3.x (Boards Manager:
  "esp32" by Espressif, version 3.0 or newer).
  Libraries (Library Manager): "U8g2" by olikraus. Nothing else.
*/
#include <Wire.h>

// ============================ CONFIG ============================
#define USE_FAULT_INPUTS 1 // touch sensor + 2 push buttons + LEDs + piezo (model panel)
#define USE_SWEEP      0   // real panel: 2N2222A load + divider (+ emitter resistor or INA219)
#define USE_INA219     0   // 1 = measure V and I with an INA219 module instead of the ADC
#define USE_OLED       1   // SSD1306 128x64 I2C (0.96")
#define OLED_SH1106    0   // set 1 for 1.3" OLEDs that use the SH1106 chip
#define USE_DHT11      1
#define USE_MPU6050    1
#define USE_ULTRASONIC 1
#define USE_LDR        0   // no LDR in the kit list; set 1 if you add one
#define USE_STEPPER    1   // 28BYJ-48 + ULN2003 board
#define USE_GSM        0

// Sweep circuit values (see README wiring)
const float R_E      = 2.2;      // emitter resistor, ohms (current sense). Measure it!
const float R_B      = 1000.0;   // base resistor from DAC, ohms
const float DIV_TOP  = 26000.0;  // panel+ -> DIV_TOP -> GPIO34 -> DIV_BOTTOM -> GND
const float DIV_BOT  = 6500.0;   // e.g. 4 x 6.5k in series on top, 1 x 6.5k at the bottom
const float V_CAL    = 1.00;     // adjust so Voc matches your multimeter
const float I_CAL    = 1.00;     // adjust so Isc matches your multimeter (10 A / mA range)
const int   SETTLE_US = 600;     // wait after each DAC step

// Pins (ESP32 WROOM DevKit)
const int PIN_TRIG  = 5, PIN_ECHO = 18;   // ECHO through a divider (5 V -> 3.3 V)
const int PIN_TOUCH = 36;   // touch module SIG (labelled VP on most boards)
const int PIN_BCONN = 32;   // push button to GND: loose connector
const int PIN_BBYP  = 19;   // push button to GND: bypass diode failure
const int PIN_LED_G = 23;   // green LED (+ resistor) to GND
const int PIN_LED_R = 26;   // red LED (+ resistor) to GND
const int PIN_PIEZO = 2;    // piezo + to GPIO2, - to GND (onboard blue LED blinks too)
const int PIN_DHT   = 4;
const int PIN_BTN   = 0;    // BOOT button: sweep (real panel) / clear all faults (model)
const int STEP_PINS[4] = {13, 14, 27, 33};  // ULN2003 IN1..IN4
const int PIN_DAC   = 25;   // real panel: -> R_B -> 2N2222A base
const int PIN_VPV   = 34;   // real panel: voltage divider
const int PIN_VE    = 35;   // real panel: emitter (top of R_E) = current sense
const int PIN_LDR   = 39;   // optional light sensor (VN)
const int GSM_RX = 16, GSM_TX = 17;
// I2C: SDA 21, SCL 22 (OLED 0x3C, MPU6050 0x68, INA219 0x40, BMP280 0x76 can share it)
// ================================================================

#if USE_OLED
  #include <U8g2lib.h>
  #if OLED_SH1106
    U8G2_SH1106_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);
  #else
    U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);
  #endif
#endif
HardwareSerial &gsm = Serial2;

const int MAXP = 256;
float sv[MAXP], si[MAXP];
int np = 0;
float lastTemp = NAN, lastTilt = NAN, lastDist = 400, ldrMax = 1;
String inbuf;
bool dust = false, conn = false, bypassFail = false, lastTouch = false;
bool lastB1 = true, lastB2 = true;
int ledState = -1;   // 1 healthy, 0 fault

// ---------------------------------------------------------------- helpers
float adcMv(int pin, int n = 16) {
  uint32_t a = 0;
  for (int k = 0; k < n; k++) a += analogReadMilliVolts(pin);
  return (float)a / n;
}

void oledShow(const String &a, const String &b, const String &c, const String &d = "") {
#if USE_OLED
  oled.clearBuffer();
  oled.setFont(u8g2_font_7x14B_tr); oled.drawStr(0, 13, a.c_str());
  oled.setFont(u8g2_font_6x10_tr);
  oled.drawStr(0, 30, b.c_str()); oled.drawStr(0, 44, c.c_str()); oled.drawStr(0, 58, d.c_str());
  oled.sendBuffer();
#endif
}

// ---------------------------------------------------------------- INA219 (no library)
#if USE_INA219
int16_t inaRead(uint8_t reg) {
  Wire.beginTransmission(0x40); Wire.write(reg); Wire.endTransmission();
  Wire.requestFrom(0x40, 2);
  return (int16_t)((Wire.read() << 8) | Wire.read());
}
void inaVI(float &v, float &i) {   // INA219 default config: 32 V, +-320 mV, 0.1 ohm shunt on the module
  float shunt_mV = inaRead(0x01) * 0.01;
  float bus_V = ((uint16_t)inaRead(0x02) >> 3) * 0.004;
  i = shunt_mV / 0.1 / 1000.0;     // A
  v = bus_V + shunt_mV / 1000.0;   // panel voltage (INA219 on the high side)
}
#endif

void readVI(int dacCode, float &v, float &i) {
#if USE_INA219
  float va = 0, ia = 0, vv, ii;
  for (int k = 0; k < 4; k++) { inaVI(vv, ii); va += vv; ia += ii; }
  v = va / 4 * V_CAL; i = ia / 4 * I_CAL;
#else
  v = adcMv(PIN_VPV) / 1000.0 * (DIV_TOP + DIV_BOT) / DIV_BOT * V_CAL;
  float ve = adcMv(PIN_VE) / 1000.0;                       // emitter voltage
  float ib = (dacCode * 3.3 / 255.0 - 0.70 - ve) / R_B;    // base current also flows in R_E
  if (ib < 0) ib = 0;
  i = (ve / R_E - ib) * I_CAL;
  if (i < 0) i = 0;
#endif
}

// ---------------------------------------------------------------- the sweep
void doSweep(bool toSerial) {
#if USE_SWEEP
  np = 0;
  dacWrite(PIN_DAC, 0); delay(20);
  float v, i;
  readVI(0, v, i); i = 0;                    // transistor off = open circuit
  float voc = v;
  sv[np] = v; si[np] = i; np++;
  int sat = 0; float prevV = v;
  for (int code = 30; code <= 255 && np < MAXP; code++) {
    dacWrite(PIN_DAC, code);
    delayMicroseconds(SETTLE_US);
    readVI(code, v, i);
    // keep a point only when something changed (skips the flat "still off" codes)
    if (fabs(v - sv[np - 1]) > 0.004 * voc || fabs(i - si[np - 1]) > 0.002) {
      sv[np] = v; si[np] = i; np++;
    }
    if (v < 0.03 * voc) break;
    if (i > 0.01 && fabs(v - prevV) < 0.002 * voc) sat++; else sat = 0;   // saturated: nothing changes
    prevV = v;
    if (sat > 12) break;
  }
  dacWrite(PIN_DAC, 0);                      // off again: no heat between sweeps

  float pmax = 0, isc = 0;
  for (int k = 0; k < np; k++) { pmax = max(pmax, sv[k] * si[k]); isc = max(isc, si[k]); }
  oledShow("Sweep done", "Voc  " + String(voc, 2) + " V", "Isc  " + String(isc * 1000, 0) + " mA",
           "Pmax " + String(pmax * 1000, 0) + " mW  (" + String(np) + " pts)");
  if (!toSerial) return;
  Serial.print("{\"type\":\"curve\",\"v\":[");
  for (int k = 0; k < np; k++) { if (k) Serial.print(','); Serial.print(sv[k], 3); }
  Serial.print("],\"i\":[");
  for (int k = 0; k < np; k++) { if (k) Serial.print(','); Serial.print(si[k], 4); }
  Serial.print("]");
  if (!isnan(lastTemp)) { Serial.print(",\"temp\":"); Serial.print(lastTemp, 1); }
#if USE_LDR
  Serial.print(",\"g\":"); Serial.print(adcMv(PIN_LDR), 0);
#endif
  Serial.println("}");
#else
  Serial.println("{\"type\":\"hello\",\"note\":\"USE_SWEEP is 0\"}");
#endif
}

// ---------------------------------------------------------------- DHT11 (no library)
bool readDHT11(float &t, float &h) {
  uint8_t d[5] = {0};
  pinMode(PIN_DHT, OUTPUT); digitalWrite(PIN_DHT, LOW); delay(20);
  digitalWrite(PIN_DHT, HIGH); delayMicroseconds(30);
  pinMode(PIN_DHT, INPUT_PULLUP);
  if (pulseIn(PIN_DHT, LOW, 200) == 0) return false;      // sensor answers ~80 us low
  if (pulseIn(PIN_DHT, HIGH, 200) == 0) return false;     // then ~80 us high
  for (int b = 0; b < 40; b++) {
    unsigned long hi = pulseIn(PIN_DHT, HIGH, 200);         // 26 us = 0, 70 us = 1
    if (hi == 0) return false;
    d[b / 8] <<= 1;
    if (hi > 45) d[b / 8] |= 1;
  }
  if ((uint8_t)(d[0] + d[1] + d[2] + d[3]) != d[4]) return false;
  h = d[0]; t = d[2] + d[3] * 0.1;
  return true;
}

// ---------------------------------------------------------------- MPU6050 tilt (no library)
float readTiltDeg() {
  Wire.beginTransmission(0x68); Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) return NAN;
  Wire.requestFrom(0x68, 6);
  if (Wire.available() < 6) return NAN;
  int16_t ax = (Wire.read() << 8) | Wire.read();
  int16_t ay = (Wire.read() << 8) | Wire.read();
  int16_t az = (Wire.read() << 8) | Wire.read();
  // angle between the board's Z axis and vertical = panel tilt if the board lies flat on the panel
  return atan2(sqrt((float)ax * ax + (float)ay * ay), (float)az) * 180.0 / PI;
}

// ---------------------------------------------------------------- stepper wiper (28BYJ-48)
const uint8_t HALF[8][4] = {{1,0,0,0},{1,1,0,0},{0,1,0,0},{0,1,1,0},{0,0,1,0},{0,0,1,1},{0,0,0,1},{1,0,0,1}};
void stepMove(long steps, int usPerStep = 1500) {
  static int ph = 0;
  int dir = steps > 0 ? 1 : -1;
  for (long s = 0; s < labs(steps); s++) {
    ph = (ph + dir + 8) % 8;
    for (int k = 0; k < 4; k++) digitalWrite(STEP_PINS[k], HALF[ph][k]);
    delayMicroseconds(usPerStep);
    if ((s & 63) == 0) yield();
  }
  for (int k = 0; k < 4; k++) digitalWrite(STEP_PINS[k], 0);   // coils off: no heat
}
void wipe(int passes) {
  oledShow("Cleaning...", "wiper passes: " + String(passes), "", "");
  for (int p = 0; p < passes; p++) { stepMove(1400); stepMove(-1400); }   // ~120 deg arc
  dust = false;
  Serial.println("{\"type\":\"cleaned\"}");
}

// ---------------------------------------------------------------- GSM
String gsmCmd(const String &cmd, unsigned long waitMs = 1500) {
  while (gsm.available()) gsm.read();
  gsm.println(cmd);
  String r; unsigned long t0 = millis();
  while (millis() - t0 < waitMs) {
    while (gsm.available()) r += (char)gsm.read();
    if (r.indexOf("OK") >= 0 || r.indexOf("ERROR") >= 0) break;
  }
  r.trim(); r.replace("\"", "'"); r.replace("\r", " "); r.replace("\n", " ");
  return r;
}
bool sendSms(const String &number, const String &text) {
  gsmCmd("AT"); gsmCmd("AT+CMGF=1");
  gsm.print("AT+CMGS=\""); gsm.print(number); gsm.println("\"");
  unsigned long t0 = millis(); bool prompt = false;
  while (millis() - t0 < 5000 && !prompt) while (gsm.available()) if (gsm.read() == '>') prompt = true;
  if (!prompt) { gsm.write(27); return false; }
  gsm.print(text); gsm.write(26);
  String r; t0 = millis();
  while (millis() - t0 < 20000) {
    while (gsm.available()) r += (char)gsm.read();
    if (r.indexOf("+CMGS") >= 0) return true;
    if (r.indexOf("ERROR") >= 0) return false;
  }
  return false;
}

// ---------------------------------------------------------------- model-panel fault inputs
void beep(int n) {
  for (int k = 0; k < n; k++) {
    ledcWriteTone(PIN_PIEZO, 2700); delay(90);   // piezo resonates around 2.7 kHz
    ledcWriteTone(PIN_PIEZO, 0);    delay(70);
  }
}
void faultInputs() {
#if USE_FAULT_INPUTS
  bool t = digitalRead(PIN_TOUCH);
  if (t && !lastTouch) { dust = !dust; oledShow(dust ? "Dust added" : "Dust removed", "touch sensor", "", ""); }
  lastTouch = t;
  bool b1 = digitalRead(PIN_BCONN);
  if (!b1 && lastB1) { conn = !conn; oledShow(conn ? "Loose connector" : "Connector fixed", "button 1", "", ""); delay(40); }
  lastB1 = b1;
  bool b2 = digitalRead(PIN_BBYP);
  if (!b2 && lastB2) { bypassFail = !bypassFail; oledShow(bypassFail ? "Bypass diode fail" : "Diode replaced", "button 2", "", ""); delay(40); }
  lastB2 = b2;
#endif
}

// ---------------------------------------------------------------- commands
String field(const String &s, int n) {   // n-th '|' separated field
  int start = 0;
  for (int k = 0; k < n; k++) { start = s.indexOf('|', start) + 1; if (start == 0) return ""; }
  int end = s.indexOf('|', start);
  return end < 0 ? s.substring(start) : s.substring(start, end);
}

void handleLine(String line) {
  line.trim();
  if (line == "PING") Serial.println("{\"type\":\"hello\",\"fw\":\"pvdoctor-2.0\"}");
  else if (line == "SWEEP") doSweep(true);
  else if (line.startsWith("SHOW|")) {
    String label = field(line, 1);
    oledShow(label, field(line, 2), field(line, 3), field(line, 4));
#if USE_FAULT_INPUTS
    int ok = (label.startsWith("Healthy") || label.startsWith("Healthy ref")) ? 1 : 0;
    digitalWrite(PIN_LED_G, ok); digitalWrite(PIN_LED_R, !ok);
    if (ok != ledState && !ok) beep(2);
    if (ok != ledState && ok && ledState == 0) beep(1);
    ledState = ok;
#endif
  }
  else if (line.startsWith("CLEAN")) {
#if USE_STEPPER
    int n = line.length() > 6 ? field(line, 1).toInt() : 1;
    wipe(n < 1 ? 1 : n);
#else
    dust = false;
    Serial.println("{\"type\":\"cleaned\",\"note\":\"no stepper\"}");
#endif
  } else if (line.startsWith("SMS|")) {
#if USE_GSM
    bool ok = sendSms(field(line, 1), field(line, 2));
#else
    bool ok = false;
#endif
    Serial.print("{\"type\":\"sms\",\"ok\":"); Serial.print(ok ? "true" : "false"); Serial.println("}");
  } else if (line == "GSM") {
#if USE_GSM
    Serial.println("{\"type\":\"gsm\",\"at\":\"" + gsmCmd("AT") + "\",\"signal\":\"" + gsmCmd("AT+CSQ") + "\",\"reg\":\"" + gsmCmd("AT+CREG?") + "\"}");
#endif
  }
}

float readDistanceCm() {
  digitalWrite(PIN_TRIG, LOW); delayMicroseconds(3);
  digitalWrite(PIN_TRIG, HIGH); delayMicroseconds(10); digitalWrite(PIN_TRIG, LOW);
  unsigned long us = pulseIn(PIN_ECHO, HIGH, 25000UL);
  return us == 0 ? 400.0 : us * 0.0343 / 2.0;
}

// ---------------------------------------------------------------- setup / loop
void setup() {
  Serial.begin(115200);
  Wire.begin(21, 22);
  pinMode(PIN_BTN, INPUT_PULLUP);
#if USE_SWEEP
  dacWrite(PIN_DAC, 0);
  analogSetPinAttenuation(PIN_VPV, ADC_11db);   // 0-3.1 V
  analogSetPinAttenuation(PIN_VE, ADC_2_5db);   // 0-1.2 V, better resolution for the small sense voltage
#endif
#if USE_LDR
  analogSetPinAttenuation(PIN_LDR, ADC_11db);
#endif
#if USE_FAULT_INPUTS
  pinMode(PIN_TOUCH, INPUT);
  pinMode(PIN_BCONN, INPUT_PULLUP); pinMode(PIN_BBYP, INPUT_PULLUP);
  pinMode(PIN_LED_G, OUTPUT); pinMode(PIN_LED_R, OUTPUT);
  ledcAttach(PIN_PIEZO, 2700, 8);   // ESP32 Arduino core 3.x
  beep(1);
#endif
#if USE_OLED
  oled.begin();
#endif
#if USE_MPU6050
  Wire.beginTransmission(0x68); Wire.write(0x6B); Wire.write(0); Wire.endTransmission();  // wake up
#endif
#if USE_ULTRASONIC
  pinMode(PIN_TRIG, OUTPUT); pinMode(PIN_ECHO, INPUT);
#endif
#if USE_STEPPER
  for (int k = 0; k < 4; k++) { pinMode(STEP_PINS[k], OUTPUT); digitalWrite(STEP_PINS[k], 0); }
#endif
#if USE_GSM
  gsm.begin(9600, SERIAL_8N1, GSM_RX, GSM_TX); delay(1000); gsmCmd("ATE0");
#endif
  oledShow("PV Doctor", "ready", "BOOT button = sweep", "or use the Pi page");
  Serial.println("{\"type\":\"hello\",\"fw\":\"pvdoctor-2.0\"}");
}

unsigned long lastSend = 0, lastDht = 0;

void loop() {
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n') { handleLine(inbuf); inbuf = ""; }
    else if (inbuf.length() < 240) inbuf += ch;
  }
  if (digitalRead(PIN_BTN) == LOW) {          // handheld mode
    delay(30);
    if (digitalRead(PIN_BTN) == LOW) {
#if USE_SWEEP
      doSweep(true);
#else
      dust = conn = bypassFail = false;      // model panel: reset all injected faults
      oledShow("All faults cleared", "BOOT button", "", "");
#endif
      while (digitalRead(PIN_BTN) == LOW) delay(10);
    }
  }
#if USE_DHT11
  if (millis() - lastDht > 2500) {            // DHT11: at most one read every 2 s
    lastDht = millis();
    float t, h;
    if (readDHT11(t, h)) lastTemp = t;
  }
#endif
  faultInputs();
  if (millis() - lastSend >= 200) {
    lastSend = millis();
    Serial.print("{\"type\":\"sensors\"");
#if USE_FAULT_INPUTS
    Serial.print(",\"dust\":"); Serial.print(dust ? 1 : 0);
    Serial.print(",\"conn\":"); Serial.print(conn ? 1 : 0);
    Serial.print(",\"bypass\":"); Serial.print(bypassFail ? 1 : 0);
#endif
#if USE_ULTRASONIC
    lastDist = readDistanceCm();
    Serial.print(",\"dist_cm\":"); Serial.print(lastDist, 1);
#endif
#if USE_LDR
    float l = adcMv(PIN_LDR); if (l > ldrMax) ldrMax = l;
    Serial.print(",\"light\":"); Serial.print(l, 0); Serial.print(",\"light_max\":"); Serial.print(ldrMax, 0);
#endif
#if USE_MPU6050
    lastTilt = readTiltDeg();
    if (!isnan(lastTilt)) { Serial.print(",\"tilt_deg\":"); Serial.print(lastTilt, 1); }
#endif
    if (!isnan(lastTemp)) { Serial.print(",\"temp_c\":"); Serial.print(lastTemp, 1); }
#if USE_SWEEP && !USE_INA219
    // open-circuit voltage while idle (transistor off)
    Serial.print(",\"v_panel\":");
    Serial.print(adcMv(PIN_VPV, 8) / 1000.0 * (DIV_TOP + DIV_BOT) / DIV_BOT * V_CAL, 2);
#endif
    Serial.println("}");
  }
}
