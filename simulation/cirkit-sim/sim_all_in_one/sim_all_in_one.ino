/*
  SolarFleet string monitor, Cirkit Designer simulation: SINGLE-BOARD FALLBACK
  ---------------------------------------------------------------------------
  Board in Cirkit Designer: ESP32 (DevKitC V4).

  Use this if the two-board version (sim_inverter + sim_gateway) won't talk over
  the TX/RX wires in the simulator. One ESP32 runs both halves: the simulated
  6-string inverter and the on-site detection (same rules as edge/edge.py).
  The only thing missing is the Modbus wire hop between the two boards.

  Wiring (see the guide for the full table):
    GPIO23,22,21,19,18,5 -> 220 ohm -> red LED -> GND  (string 1..6: on = weak, blinking = open)
    GPIO4   -> 220 ohm -> green LED -> GND              (on = all strings healthy)
    GPIO26  -> 220 ohm -> blue LED -> GND               (on = uplink online)
    GPIO15  -> push button -> GND                       (FAULT: short = weaken next string,
                                                         hold 1 s = cloud, hold 3 s = open string)
    GPIO14  -> push button -> GND                       (INTERNET: toggle online/offline)
    GPIO27  -> buzzer + (buzzer - to GND)
    GPIO34  <- potentiometer wiper (ends on 3V3 and GND) = sunlight
*/
#include <Arduino.h>

#define NUM_STRINGS  6
#define NREG         32
#define POLL_MS      2000
#define BTN_FAULT    15
#define BTN_NET      14
#define POT_SUN      34
#define USE_POT      1
#define BUZZER       27
#define LED_OK       4
#define LED_ONLINE   26
const uint8_t STRING_LED[NUM_STRINGS] = {23, 22, 21, 19, 18, 5};

#define WEAK_BELOW      0.85f
#define OPEN_BELOW      0.10f
#define CLEAR_ABOVE     0.93f
#define CONFIRM_SAMPLES 3
#define MIN_MEDIAN_A    0.5f

uint16_t regs[NREG];
int  faultString = 0;
bool faultOpen   = false;
uint32_t cloudStart = 0, cloudUntil = 0;
float mismatch[NUM_STRINGS] = {1.00f, 0.985f, 1.012f, 0.995f, 1.006f, 0.978f};

enum State { ST_OK, ST_WEAK, ST_OPEN };
struct StringState { float baseline = 1.0f; State state = ST_OK; int badRun = 0, goodRun = 0; };
StringState str[NUM_STRINGS];
bool online = true;
bool commLost = false;   // never true here (no wire to lose), kept so the shared code is unchanged
uint32_t backlogReadings = 0, backlogAlerts = 0, totalAlerts = 0;

// ------------------------------------------------------------ inverter simulation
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

// ------------------------------------------------------------ alerts (same as sim_gateway)
void beep(int times) {
  for (int k = 0; k < times; k++) { tone(BUZZER, 2000, 120); delay(180); }
  noTone(BUZZER);
}

void raiseAlert(const char* severity, const char* text) {
  totalAlerts++;
  if (!online) backlogAlerts++;
  Serial.printf("[ALERT %s] %s%s\n", severity, text, online ? "" : "  (detected while OFFLINE, saved)");
  beep(strcmp(severity, "critical") == 0 ? 3 : 2);
}

void clearAlert(const char* text) {
  if (!online) backlogAlerts++;
  Serial.printf("[CLEAR] %s\n", text);
}

// ------------------------------------------------------------ detection (port of edge.py)
float medianOf(const float* x, int n) {
  float s[NUM_STRINGS];
  for (int i = 0; i < n; i++) s[i] = x[i];
  for (int i = 1; i < n; i++) { float v = s[i]; int j = i - 1; while (j >= 0 && s[j] > v) { s[j + 1] = s[j]; j--; } s[j + 1] = v; }
  return (n % 2) ? s[n / 2] : 0.5f * (s[n / 2 - 1] + s[n / 2]);
}

void step(int k, float ratio, float lostW) {
  StringState& s = str[k];
  State target = ratio < OPEN_BELOW ? ST_OPEN : (ratio < WEAK_BELOW ? ST_WEAK : ST_OK);
  char msg[140];
  if (target != ST_OK) {
    s.goodRun = 0;
    s.badRun++;
    if (s.badRun >= CONFIRM_SAMPLES && s.state != target) {
      if (target == ST_OPEN) {
        snprintf(msg, sizeof msg, "String %d carries no current. Check its fuse, connectors and cable.", k + 1);
        raiseAlert("critical", msg);
      } else {
        snprintf(msg, sizeof msg, "String %d is producing %d%% of the other strings (about %.1f kW lost). Check dirt, shading, panels.",
                 k + 1, (int)lroundf(ratio * 100), lostW / 1000.0f);
        raiseAlert("warning", msg);
      }
      s.state = target;
    }
  } else if (ratio > CLEAR_ABOVE) {
    s.badRun = 0;
    s.goodRun++;
    if (s.state != ST_OK && s.goodRun >= CONFIRM_SAMPLES) {
      snprintf(msg, sizeof msg, "String %d back to normal", k + 1);
      clearAlert(msg);
      s.state = ST_OK;
    }
  } else {
    s.badRun = 0;   // grey zone: keep the current state
  }
}

void analyse() {
  int n = regs[1];
  if (n < 3 || n > NUM_STRINGS) n = NUM_STRINGS;
  float cur[NUM_STRINGS], volt[NUM_STRINGS];
  for (int k = 0; k < n; k++) { volt[k] = regs[10 + 2 * k] / 10.0f; cur[k] = regs[11 + 2 * k] / 100.0f; }
  float med = medianOf(cur, n);
  bool lowLight = med < MIN_MEDIAN_A;

  float ratios[NUM_STRINGS];
  for (int k = 0; k < n; k++) {        // detect first, so alert lines print above the status line
    StringState& s = str[k];
    float raw = med > 0 ? cur[k] / med : 0.0f;
    ratios[k] = raw / s.baseline;
    float lostW = max(0.0f, med * s.baseline - cur[k]) * volt[k];
    if (!lowLight) {
      step(k, ratios[k], lostW);
      if (s.state == ST_OK && raw > 0.9f && raw < 1.1f) s.baseline += 0.02f * (raw - s.baseline);
    }
  }
  Serial.printf("sun %4u W/m2 | median %.2f A |", regs[2], med);
  for (int k = 0; k < n; k++) {
    const char* tag = str[k].state == ST_OPEN ? "OPEN" : str[k].state == ST_WEAK ? "weak" : "ok";
    Serial.printf(" S%d %3d%% %-4s", k + 1, (int)lroundf(ratios[k] * 100), tag);
  }
  if (lowLight) Serial.print(" | too dark to judge");
  if (!online) { backlogReadings++; Serial.printf(" | OFFLINE, %lu waiting", (unsigned long)(backlogReadings + backlogAlerts)); }
  Serial.println();
}

// ------------------------------------------------------------ outputs and inputs
void updateLeds() {
  bool blink = (millis() / 300) % 2;
  bool anyBad = false;
  for (int k = 0; k < NUM_STRINGS; k++) {
    bool on = str[k].state == ST_WEAK || (str[k].state == ST_OPEN && blink);
    if (str[k].state != ST_OK) anyBad = true;
    digitalWrite(STRING_LED[k], on ? HIGH : LOW);
  }
  digitalWrite(LED_OK, commLost ? (blink ? HIGH : LOW) : (anyBad ? LOW : HIGH));
  digitalWrite(LED_ONLINE, online ? HIGH : LOW);
}

void pollNetButton() {
  static bool wasDown = false;
  static uint32_t downAt = 0;
  bool down = digitalRead(BTN_NET) == LOW;
  if (down && !wasDown) downAt = millis();
  if (!down && wasDown && millis() - downAt > 30) {
    online = !online;
    if (online) {
      Serial.printf("# UPLINK back ONLINE: sent backlog of %lu readings and %lu alert updates to SolarFleet\n",
                    (unsigned long)backlogReadings, (unsigned long)backlogAlerts);
      backlogReadings = backlogAlerts = 0;
    } else {
      Serial.println("# UPLINK OFFLINE (simulated): still detecting, saving everything locally");
    }
  }
  wasDown = down;
}

void setup() {
  Serial.begin(115200);
  for (int k = 0; k < NUM_STRINGS; k++) pinMode(STRING_LED[k], OUTPUT);
  pinMode(LED_OK, OUTPUT);
  pinMode(LED_ONLINE, OUTPUT);
  pinMode(BUZZER, OUTPUT);
  pinMode(BTN_FAULT, INPUT_PULLUP);
  pinMode(BTN_NET, INPUT_PULLUP);
  randomSeed(esp_random());
  simulate();
  Serial.println("# SINGLE-BOARD demo ready: inverter simulation + on-site detection");
}

void loop() {
  static uint32_t lastSim = 0, lastAnalyse = 0;
  pollButton();
  pollUsbCommands();
  pollNetButton();
  updateLeds();
  if (millis() - lastSim >= 1000) { lastSim = millis(); simulate(); }
  if (millis() - lastAnalyse >= POLL_MS) { lastAnalyse = millis(); analyse(); }
}
