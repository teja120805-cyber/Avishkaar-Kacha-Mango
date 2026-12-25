/*
  PV Doctor - SOLAR STRING EMULATOR  (ESP32-S3, or ESP32-C3 as a fallback)

  Behaves electrically like two 6 V mini panels in series (11 cells each, Voc ~13 V,
  Isc ~0.2 A), each with its own bypass diode. The PV Doctor tester sweeps it exactly as
  it would sweep a real panel:

     tester LOAD wire  ->  this board reads the load command (ADC)
     this board        ->  V wire = panel voltage / 5      (what a 26k/6.5k divider gives)
                       ->  I wire = panel current x 2.2 ohm (what the 2N2222A emitter resistor gives)

  At every instant it finds where its I-V curve meets the tester's load (a 2N2222A with
  1 k base resistor and 2.2 ohm emitter resistor) and outputs that operating point.
  The tester never gets a fault name: only these voltages.

  Judges inject faults on the cardboard panel:
     hand over the HC-SR04   -> shade on 3 cells of panel B (closer = darker)
     touch pad (tap)         -> dust on both panels, on/off
     button 1                -> loose / corroded connector (+15 ohm), on/off
     button 2                -> shorted bypass diode on panel A, on/off
     BOOT                    -> clear everything

  Over USB it prints {"type":"truth",...} 5x a second. The laptop uses it ONLY to score a
  verdict after the verdict is locked, and to send string power to SolarFleet like an
  inverter would. The diagnosis never reads it.

  Arduino IDE: ESP32 core 3.x. Board "ESP32S3 Dev Module" (or "ESP32C3 Dev Module").
  If you use the S3's native USB port: Tools > USB CDC On Boot > Enabled.
  No libraries needed.
*/

// ============================ PINS (S3 default; C3 alternative in comments) ============================
const int PIN_VSIG  = 4;    // PWM -> 6.5k -> [cap to GND] -> V wire      (C3: 4)
const int PIN_ISIG  = 5;    // PWM -> 6.5k -> [cap to GND] -> I wire      (C3: 5)
const int PIN_LOAD  = 6;    // ADC <- 6.5k <- LOAD wire from tester DAC   (C3: 3, an ADC1 pin)
const int PIN_TRIG  = 15;   // HC-SR04 TRIG                               (C3: 6)
const int PIN_ECHO  = 16;   // HC-SR04 ECHO through divider               (C3: 7)
const int PIN_TOUCH = 17;   // touch module SIG                           (C3: 10)
const int PIN_BCONN = 18;   // button 1 to GND                            (C3: 1)
const int PIN_BBYP  = 7;    // button 2 to GND                            (C3: 2)
const int PIN_BOOT  = 0;    // on-board BOOT button                       (C3: 9)

// ============================ PANEL MODEL (change to taste) ============================
const int   CELLS      = 11;      // cells per panel
const float ISC        = 0.20;    // A, short-circuit current at full sun
const float VOC_CELL   = 0.60;    // V per cell at full sun
const float NVT        = 0.032;   // diode thermal voltage x ideality, per cell
const float RS_CELL    = 0.03;    // ohm-equivalent (normalised units, Isc = 1)
const float RSH_CELL   = 40.0;    // shunt (normalised)
const float VF_BYPASS  = 0.65;    // V, bypass diode forward drop
const float R_WIRING   = 0.5;     // ohm, normal wiring
const float R_LOOSE    = 15.0;    // ohm, added by a loose connector
const float DUST_LOSS  = 0.35;    // fraction of light lost to dust
const int   SHADED_CELLS = 3;     // cells of panel B under the hand

// ============================ TESTER LOAD MODEL (matches the real front-end) ============================
const float RE = 2.2, RB = 1000.0, HFE = 150.0, VBE = 0.65, VCE_SAT = 0.2;
const float V_DIV = 5.0;          // V wire = Vpanel / 5
const float PWM_VREF = 3.30;      // PWM high level (measure your 3V3 pin and put it here)

// ============================ state ============================
bool dust = false, loose = false, bypassShort = false;
float shade = 0;                  // 0..1
float distCm = 400;
const int NP = 220;
float tabI[NP], tabV[NP];         // I-V table: tabV[k] = string voltage at current tabI[k] (A), V decreasing
int ntab = 0;
float pmpW = 0, vocV = 0, iscA = 0;
float opV = 0, opI = 0, vcmd = 0;

// ---------------------------------------------------------------- cell physics
// voltage of one cell (V) carrying current i (normalised to Isc = 1) with photocurrent il
float cellV(float i, float il) {
  const float i0 = expf(-VOC_CELL / NVT);
  float lo = -12.0, hi = VOC_CELL + 0.2;
  for (int k = 0; k < 40; k++) {
    float v = 0.5f * (lo + hi), vd = v + i * RS_CELL;
    float x = vd / NVT; if (x > 60) x = 60;
    float f = il - i0 * (expf(x) - 1.0f) - vd / RSH_CELL - i;
    if (f > 0) lo = v; else hi = v;   // f falls as v rises
  }
  return 0.5f * (lo + hi);
}

// string voltage (V, real units) at current iA (A)
float stringV(float iA) {
  float g = dust ? (1.0f - DUST_LOSS) : 1.0f;
  float i = iA / ISC;                                   // normalised
  float ilA = g, ilB = g, ilShade = g * (1.0f - 0.85f * shade);
  // panel A (all cells equal) - bypassed completely if its diode is shorted
  float vA = bypassShort ? 0.0f : CELLS * cellV(i, ilA);
  if (vA < -VF_BYPASS) vA = -VF_BYPASS;
  // panel B: SHADED_CELLS cells darker
  float vB = (CELLS - SHADED_CELLS) * cellV(i, ilB) + SHADED_CELLS * cellV(i, ilShade);
  if (vB < -VF_BYPASS) vB = -VF_BYPASS;
  float r = R_WIRING + (loose ? R_LOOSE : 0);
  return vA + vB - iA * r;
}

void buildTable() {
  // current grid: even steps plus dense points just below each photocurrent (where the curve is steep)
  float g = dust ? (1.0f - DUST_LOSS) : 1.0f;
  float knees[2] = {g * ISC, g * (1.0f - 0.85f * shade) * ISC};
  ntab = 0;
  for (int k = 0; k < 120 && ntab < NP; k++) tabI[ntab++] = ISC * 1.25f * k / 119.0f;
  for (int q = 0; q < 2; q++)
    for (int k = 0; k < 50 && ntab < NP; k++) tabI[ntab++] = knees[q] * (1.0f - powf(10.0f, -0.08f * k - 0.5f));
  // sort currents (insertion sort, small n)
  for (int a = 1; a < ntab; a++) { float t = tabI[a]; int b = a - 1; while (b >= 0 && tabI[b] > t) { tabI[b + 1] = tabI[b]; b--; } tabI[b + 1] = t; }
  for (int k = 0; k < ntab; k++) tabV[k] = stringV(tabI[k]);
  vocV = tabV[0]; iscA = 0; pmpW = 0;
  for (int k = 0; k < ntab; k++) {
    if (tabV[k] >= 0) { iscA = tabI[k]; float p = tabV[k] * tabI[k]; if (p > pmpW) pmpW = p; }
  }
}

// panel current (A) at string voltage v, from the table (V falls as I rises)
float panelI(float v) {
  if (v >= tabV[0]) return 0;
  for (int k = 1; k < ntab; k++) {
    if (tabV[k] <= v) {
      float t = (v - tabV[k - 1]) / (tabV[k] - tabV[k - 1]);
      return tabI[k - 1] + t * (tabI[k] - tabI[k - 1]);
    }
  }
  return tabI[ntab - 1];
}

// current the tester's 2N2222A load would draw at voltage v, for DAC command vc
float loadI(float v, float vc) {
  float iact = (vc - VBE) / (RE + RB / HFE);
  if (iact <= 0) return 0;
  float isat = (v - VCE_SAT) / RE;                       // saturated: transistor ~ 0.2 V + RE
  if (isat < 0) isat = 0;
  return isat < iact ? isat : iact;
}

void solveOperatingPoint(float vc) {
  float lo = 0, hi = vocV > 0 ? vocV : 0.01;             // panelI - loadI falls as v rises
  for (int k = 0; k < 30; k++) {
    float v = 0.5f * (lo + hi);
    if (panelI(v) - loadI(v, vc) > 0) lo = v; else hi = v;
  }
  opV = 0.5f * (lo + hi);
  opI = panelI(opV);
}

void writeOutputs() {
  float vs = opV / V_DIV, is = opI * RE;
  int dv = (int)(vs / PWM_VREF * 1023.0f + 0.5f), di = (int)(is / PWM_VREF * 1023.0f + 0.5f);
  ledcWrite(PIN_VSIG, constrain(dv, 0, 1023));
  ledcWrite(PIN_ISIG, constrain(di, 0, 1023));
}

// ---------------------------------------------------------------- inputs
float readDistanceCm() {
  digitalWrite(PIN_TRIG, LOW); delayMicroseconds(3);
  digitalWrite(PIN_TRIG, HIGH); delayMicroseconds(10); digitalWrite(PIN_TRIG, LOW);
  unsigned long us = pulseIn(PIN_ECHO, HIGH, 4500UL);     // short timeout (~75 cm) keeps the load loop responsive
  return us == 0 ? 400.0f : us * 0.0343f / 2.0f;
}

bool lastTouch = false, lastB1 = true, lastB2 = true, lastBoot = true;
unsigned long tB1 = 0, tB2 = 0;

bool pollInputs() {
  bool changed = false;
  bool t = digitalRead(PIN_TOUCH);
  if (t && !lastTouch) { dust = !dust; changed = true; }
  lastTouch = t;
  bool b1 = digitalRead(PIN_BCONN);
  if (!b1 && lastB1 && millis() - tB1 > 250) { loose = !loose; changed = true; tB1 = millis(); }
  lastB1 = b1;
  bool b2 = digitalRead(PIN_BBYP);
  if (!b2 && lastB2 && millis() - tB2 > 250) { bypassShort = !bypassShort; changed = true; tB2 = millis(); }
  lastB2 = b2;
  bool bb = digitalRead(PIN_BOOT);
  if (!bb && lastBoot) { dust = loose = bypassShort = false; changed = true; }
  lastBoot = bb;
  return changed;
}

void printTruth() {
  Serial.print("{\"type\":\"truth\",\"fw\":\"pvdoctor-emulator-1\",\"faults\":[");
  bool first = true;
  auto add = [&](const char *s) { if (!first) Serial.print(','); Serial.print('"'); Serial.print(s); Serial.print('"'); first = false; };
  if (shade > 0.05) add("partial_shading");
  if (dust) add("soiling");
  if (loose) add("series_resistance");
  if (bypassShort) add("bypass_diode_short");
  Serial.print("],\"shade\":"); Serial.print(shade, 2);
  Serial.print(",\"dist_cm\":"); Serial.print(distCm, 1);
  Serial.print(",\"pmp_w\":"); Serial.print(pmpW, 3);
  Serial.print(",\"voc\":"); Serial.print(vocV, 2);
  Serial.print(",\"isc\":"); Serial.print(iscA, 3);
  Serial.print(",\"vcmd\":"); Serial.print(vcmd, 3);
  Serial.print(",\"op_v\":"); Serial.print(opV, 2);
  Serial.print(",\"op_i\":"); Serial.print(opI, 3);
  Serial.println("}");
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_TRIG, OUTPUT); pinMode(PIN_ECHO, INPUT);
  pinMode(PIN_TOUCH, INPUT);
  pinMode(PIN_BCONN, INPUT_PULLUP); pinMode(PIN_BBYP, INPUT_PULLUP); pinMode(PIN_BOOT, INPUT_PULLUP);
  analogSetPinAttenuation(PIN_LOAD, ADC_11db);
  ledcAttach(PIN_VSIG, 40000, 10);   // 40 kHz, 10-bit PWM (ESP32 core 3.x)
  ledcAttach(PIN_ISIG, 40000, 10);
  buildTable();
  solveOperatingPoint(0);
  writeOutputs();
}

unsigned long lastSensor = 0, lastPrint = 0;

void loop() {
  // 1) electrical loop: as fast as possible
  uint32_t acc = 0;
  for (int k = 0; k < 8; k++) acc += analogReadMilliVolts(PIN_LOAD);
  vcmd = acc / 8.0f / 1000.0f;
  solveOperatingPoint(vcmd);
  writeOutputs();

  // 2) fault inputs, every 80 ms
  if (millis() - lastSensor > 80) {
    lastSensor = millis();
    bool changed = pollInputs();
    distCm = readDistanceCm();
    float s = (distCm > 0 && distCm < 30) ? constrain((30.0f - distCm) / 25.0f, 0.15f, 1.0f) : 0.0f;
    if (fabsf(s - shade) > 0.04f) { shade = s; changed = true; }
    if (changed) buildTable();
  }
  // 3) truth log for scoring / SolarFleet telemetry
  if (millis() - lastPrint > 200) { lastPrint = millis(); printTruth(); }
}
