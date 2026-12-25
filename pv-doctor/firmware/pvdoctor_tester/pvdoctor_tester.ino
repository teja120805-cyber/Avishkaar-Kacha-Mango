/*
  PV Doctor - TESTER  (ESP32 WROOM / DevKit: it needs the DAC on GPIO25)

  The handheld I-V curve tracer. It knows nothing about faults: it raises its load from
  zero to full, reads voltage and current at each step, plots the curve on the OLED and
  sends it to the laptop, which names the fault and sends the verdict back.

  Four probe leads:  LOAD (GPIO25 DAC)   V (GPIO34)   I (GPIO35)   GND
     FRONTEND_EMULATOR 1 : leads go to the string emulator (no other parts)
     FRONTEND_EMULATOR 0 : real panel. LOAD -> 1k -> 2N2222A base; emitter -> 2.2 ohm -> GND,
                           emitter -> GPIO35; collector -> panel+; panel+ -> 4 x 6.5k -> GPIO34 -> 6.5k -> GND

  Sweep: press the button on GPIO32 (or BOOT), or the laptop sends SWEEP.
  Laptop -> tester:  SWEEP  |  SHOW|line1|line2|line3
  Tester -> laptop:  {"type":"curve","v":[..],"i":[..]}   {"type":"tester",...} once a second

  Arduino IDE: ESP32 core 3.x, board "ESP32 Dev Module". Library: U8g2 (olikraus).
*/
#include <Wire.h>
#include <U8g2lib.h>

// ============================ CONFIG ============================
#define FRONTEND_EMULATOR 1      // 1 = string emulator, 0 = real panel + 2N2222A
#define OLED_SH1106       0      // 1 for 1.3" SH1106 OLEDs
#define USE_MPU6050       0      // optional clip-on angle check (same I2C pins)
const float CAP_UF   = 1.0;      // capacitor in the emulator's RC filters (uF). Sets the settle time.
const float R_E      = 2.2;      // emitter resistor (ohm). Measure yours.
const float R_B      = 1000.0;   // base resistor (ohm), real panel only
const float V_RATIO  = 5.0;      // divider ratio (26k + 6.5k) / 6.5k
const float V_CAL    = 1.00;     // trim so Voc matches a multimeter
const float I_CAL    = 1.00;     // trim so Isc matches a multimeter
const int   DAC_STEP = 2;        // DAC codes per sweep step (1 = more points, slower)

const int PIN_DAC = 25, PIN_V = 34, PIN_I = 35, PIN_BTN = 32, PIN_BOOT = 0;
// I2C: SDA 21, SCL 22
// ================================================================

#if OLED_SH1106
U8G2_SH1106_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);
#else
U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);
#endif

const int MAXP = 200;
float sv[MAXP], si[MAXP];
int np = 0;
float voc = 0, isc = 0, pmax = 0;
String verdict1 = "", verdict2 = "", verdict3 = "";
String inbuf;

float adcMv(int pin, int n) {
  uint32_t a = 0;
  for (int k = 0; k < n; k++) a += analogReadMilliVolts(pin);
  return (float)a / n;
}

void settle() {
#if FRONTEND_EMULATOR
  // RC filter 6.5k x C: wait ~5 time constants
  float ms = 5.0f * 6500.0f * CAP_UF * 1e-6f * 1000.0f;
  delay((unsigned long)(ms + 1));
#else
  delayMicroseconds(600);   // real panel: fast, so the transistor stays cool
#endif
}

void readVI(int code, float &v, float &i) {
  v = adcMv(PIN_V, 16) / 1000.0f * V_RATIO * V_CAL;
  float ve = adcMv(PIN_I, 16) / 1000.0f;
#if FRONTEND_EMULATOR
  i = ve / R_E * I_CAL;
#else
  float ib = (code * 3.3f / 255.0f - 0.65f - ve) / R_B;   // base current also flows through R_E
  if (ib < 0) ib = 0;
  i = (ve / R_E - ib) * I_CAL;
#endif
  if (i < 0) i = 0;
}

// ---------------------------------------------------------------- OLED
void drawCurve() {
  oled.clearBuffer();
  // plot area: x 18..127, y 0..40
  const int X0 = 18, X1 = 127, Y0 = 2, Y1 = 40;
  oled.drawHLine(X0, Y1, X1 - X0); oled.drawVLine(X0, Y0, Y1 - Y0);
  float vmax = voc > 0.1f ? voc * 1.05f : 1.0f, imax = isc > 0.001f ? isc * 1.15f : 0.01f;
  int px = -1, py = -1;
  for (int k = np - 1; k >= 0; k--) {           // points run from Voc to Isc; draw low V first
    int x = X0 + (int)(sv[k] / vmax * (X1 - X0));
    int y = Y1 - (int)(si[k] / imax * (Y1 - Y0));
    if (px >= 0) oled.drawLine(px, py, x, y); else oled.drawPixel(x, y);
    px = x; py = y;
  }
  oled.setFont(u8g2_font_5x7_tr);
  oled.drawStr(0, 7, "I"); oled.drawStr(120, 48, "V");
  char buf[40];
  if (verdict1.length()) {
    oled.setFont(u8g2_font_6x10_tr);
    oled.drawStr(0, 52, verdict1.c_str());
    oled.setFont(u8g2_font_5x7_tr);
    oled.drawStr(0, 62, verdict2.c_str());
  } else {
    snprintf(buf, sizeof(buf), "Voc %.2fV Isc %.0fmA", voc, isc * 1000); oled.drawStr(0, 52, buf);
    snprintf(buf, sizeof(buf), "Pmax %.2fW  %d pts", pmax, np);         oled.drawStr(0, 62, buf);
  }
  oled.sendBuffer();
}

void showText(const char *a, const char *b, const char *c) {
  oled.clearBuffer();
  oled.setFont(u8g2_font_7x14B_tr); oled.drawStr(0, 14, a);
  oled.setFont(u8g2_font_6x10_tr); oled.drawStr(0, 34, b); oled.drawStr(0, 50, c);
  oled.sendBuffer();
}

// ---------------------------------------------------------------- sweep
void doSweep() {
  showText("Sweeping...", "", "");
  np = 0; verdict1 = verdict2 = verdict3 = "";
  dacWrite(PIN_DAC, 0); settle(); delay(5);
  float v, i;
  readVI(0, v, i); i = 0;                       // load off = open circuit
  voc = v; sv[np] = v; si[np] = 0; np++;
  float prevV = v; int sat = 0;
  for (int code = 30; code <= 255 && np < MAXP; code += DAC_STEP) {
    dacWrite(PIN_DAC, code);
    settle();
    readVI(code, v, i);
    if (fabsf(v - sv[np - 1]) > 0.004f * voc || fabsf(i - si[np - 1]) > 0.002f) { sv[np] = v; si[np] = i; np++; }
    if (v < 0.03f * voc) break;
    if (i > 0.01f && fabsf(v - prevV) < 0.002f * voc) sat++; else sat = 0;   // fully on: nothing changes any more
    prevV = v;
    if (sat > 12) break;
  }
  dacWrite(PIN_DAC, 0);                         // load off again (no heat between sweeps)
  isc = 0; pmax = 0;
  for (int k = 0; k < np; k++) { if (si[k] > isc) isc = si[k]; if (sv[k] * si[k] > pmax) pmax = sv[k] * si[k]; }
  drawCurve();
  Serial.print("{\"type\":\"curve\",\"fw\":\"pvdoctor-tester-1\",\"v\":[");
  for (int k = 0; k < np; k++) { if (k) Serial.print(','); Serial.print(sv[k], 3); }
  Serial.print("],\"i\":[");
  for (int k = 0; k < np; k++) { if (k) Serial.print(','); Serial.print(si[k], 4); }
  Serial.println("]}");
}

// ---------------------------------------------------------------- tilt (optional)
float readTiltDeg() {
#if USE_MPU6050
  Wire.beginTransmission(0x68); Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) return NAN;
  Wire.requestFrom(0x68, 6);
  if (Wire.available() < 6) return NAN;
  int16_t ax = (Wire.read() << 8) | Wire.read(), ay = (Wire.read() << 8) | Wire.read(), az = (Wire.read() << 8) | Wire.read();
  return atan2f(sqrtf((float)ax * ax + (float)ay * ay), (float)az) * 180.0f / PI;
#else
  return NAN;
#endif
}

String field(const String &s, int n) {
  int start = 0;
  for (int k = 0; k < n; k++) { start = s.indexOf('|', start) + 1; if (start == 0) return ""; }
  int end = s.indexOf('|', start);
  return end < 0 ? s.substring(start) : s.substring(start, end);
}

void handleLine(String line) {
  line.trim();
  if (line == "SWEEP") doSweep();
  else if (line == "PING") Serial.println("{\"type\":\"tester\",\"fw\":\"pvdoctor-tester-1\"}");
  else if (line.startsWith("SHOW|")) {
    verdict1 = field(line, 1); verdict2 = field(line, 2); verdict3 = field(line, 3);
    if (np > 1) drawCurve(); else showText(verdict1.c_str(), verdict2.c_str(), verdict3.c_str());
  }
}

void setup() {
  Serial.begin(115200);
  Wire.begin(21, 22);
  pinMode(PIN_BTN, INPUT_PULLUP); pinMode(PIN_BOOT, INPUT_PULLUP);
  dacWrite(PIN_DAC, 0);
  analogSetPinAttenuation(PIN_V, ADC_11db);     // 0-3.1 V
  analogSetPinAttenuation(PIN_I, ADC_2_5db);    // 0-1.25 V: finer steps for the small current signal
#if USE_MPU6050
  Wire.beginTransmission(0x68); Wire.write(0x6B); Wire.write(0); Wire.endTransmission();
#endif
  oled.begin();
  showText("PV Doctor", FRONTEND_EMULATOR ? "probe: emulator" : "probe: real panel", "press button to sweep");
  Serial.println("{\"type\":\"tester\",\"fw\":\"pvdoctor-tester-1\"}");
}

unsigned long lastStatus = 0;

void loop() {
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n') { handleLine(inbuf); inbuf = ""; }
    else if (inbuf.length() < 200) inbuf += ch;
  }
  if (digitalRead(PIN_BTN) == LOW || digitalRead(PIN_BOOT) == LOW) {
    delay(30);
    if (digitalRead(PIN_BTN) == LOW || digitalRead(PIN_BOOT) == LOW) {
      doSweep();
      while (digitalRead(PIN_BTN) == LOW || digitalRead(PIN_BOOT) == LOW) delay(10);
    }
  }
  if (millis() - lastStatus > 1000) {
    lastStatus = millis();
    Serial.print("{\"type\":\"tester\",\"fw\":\"pvdoctor-tester-1\"");
    float t = readTiltDeg();
    if (!isnan(t)) { Serial.print(",\"tilt_deg\":"); Serial.print(t, 1); }
    Serial.print(",\"v_open\":"); Serial.print(adcMv(PIN_V, 8) / 1000.0f * V_RATIO * V_CAL, 2);
    Serial.println("}");
  }
}
