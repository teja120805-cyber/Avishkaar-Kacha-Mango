/*
  SolarFleet string monitor, Cirkit Designer simulation: BOARD 2 = site gateway
  ------------------------------------------------------------------------------
  Board in Cirkit Designer: ESP32-S3.

  In the real demo this board only reads the inverter and the Raspberry Pi 4 does
  the analysis. Cirkit Designer can't simulate a Raspberry Pi, so this sketch also
  runs the Pi's detection logic (same rules and thresholds as edge/edge.py):

    * each string's current is divided by the median of all six strings
    * below 85 % for 3 readings in a row  -> WEAK (warning)
    * below 10 % for 3 readings in a row  -> OPEN (critical)
    * above 93 % for 3 readings in a row  -> alert clears
    * a cloud drops every string together, so the ratio stays near 100 %: no alarm
    * median below 0.5 A (dusk, heavy cloud) -> too dark to judge
    * 5 failed polls in a row (10 s)      -> "inverter not answering"

  It also stands in for the offline story: the INTERNET button toggles the
  uplink. While "offline" it keeps detecting and counts what it would have to
  send; when the uplink comes back it reports the backlog.

  Wiring (see the guide for the full table):
    GPIO18 (RX)  <-  ESP32 GPIO17 (TX2)
    GPIO17 (TX)  ->  ESP32 GPIO16 (RX2)
    GND          ->  ESP32 GND
    GPIO4,5,6,7,15,16 -> 220 ohm -> red LED -> GND   (string 1..6: on = weak, blinking = open)
    GPIO8        ->  220 ohm -> green LED -> GND      (on = all healthy, blinking = inverter silent)
    GPIO10       ->  220 ohm -> blue LED -> GND       (on = uplink online)
    GPIO11       ->  push button -> GND               (INTERNET: toggle online/offline)
    GPIO12       ->  buzzer + (buzzer - to GND)       (beeps on a new alert)
*/
#include <Arduino.h>

#define SLAVE_ID     1
#define MB_BAUD      9600
#define MB_RX_PIN    18
#define MB_TX_PIN    17
#define NUM_STRINGS  6
#define REG_COUNT    (10 + 2 * NUM_STRINGS)   // registers 0..21
#define POLL_MS      2000
#define TIMEOUT_MS   500

const uint8_t STRING_LED[NUM_STRINGS] = {4, 5, 6, 7, 15, 16};
#define LED_OK       8
#define LED_ONLINE   10
#define BTN_NET      11
#define BUZZER       12

// detection settings: same values as edge/edge.py
#define WEAK_BELOW      0.85f
#define OPEN_BELOW      0.10f
#define CLEAR_ABOVE     0.93f
#define CONFIRM_SAMPLES 3
#define MIN_MEDIAN_A    0.5f
#define COMM_FAILS      5

HardwareSerial MB(1);
uint16_t regs[REG_COUNT];

enum State { ST_OK, ST_WEAK, ST_OPEN };
struct StringState { float baseline = 1.0f; State state = ST_OK; int badRun = 0, goodRun = 0; };
StringState str[NUM_STRINGS];

bool online = true;
bool commLost = false;
int  failRun = 0;
uint32_t backlogReadings = 0, backlogAlerts = 0, totalAlerts = 0;

// ------------------------------------------------------------ Modbus RTU master
uint16_t crc16(const uint8_t* buf, int len) {
  uint16_t crc = 0xFFFF;
  for (int i = 0; i < len; i++) {
    crc ^= buf[i];
    for (int b = 0; b < 8; b++) crc = (crc & 1) ? (crc >> 1) ^ 0xA001 : crc >> 1;
  }
  return crc;
}

// Returns "" on success, or a short error code.
const char* readHolding(uint8_t slave, uint16_t start, uint16_t qty, uint16_t* out) {
  uint8_t req[8] = {slave, 3, (uint8_t)(start >> 8), (uint8_t)start, (uint8_t)(qty >> 8), (uint8_t)qty};
  uint16_t c = crc16(req, 6);
  req[6] = c & 0xFF; req[7] = c >> 8;
  while (MB.available()) MB.read();
  MB.write(req, 8);
  MB.flush();

  const int expected = 5 + 2 * qty;
  uint8_t resp[5 + 2 * 64];
  int n = 0;
  uint32_t t0 = millis();
  while (millis() - t0 < TIMEOUT_MS && n < expected) {
    if (MB.available()) {
      resp[n++] = MB.read();
      if (n == 5 && (resp[1] & 0x80)) break;
    }
  }
  if (n == 0) return "timeout";
  if (n >= 5 && (resp[1] & 0x80)) return "exception";
  if (n < expected) return "short_reply";
  if (crc16(resp, n - 2) != (uint16_t)(resp[n - 2] | (resp[n - 1] << 8))) return "bad_crc";
  if (resp[0] != slave || resp[2] != 2 * qty) return "bad_reply";
  for (int i = 0; i < qty; i++) out[i] = (resp[3 + 2 * i] << 8) | resp[4 + 2 * i];
  return "";
}

// ------------------------------------------------------------ alerts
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
  MB.begin(MB_BAUD, SERIAL_8N1, MB_RX_PIN, MB_TX_PIN);
  for (int k = 0; k < NUM_STRINGS; k++) pinMode(STRING_LED[k], OUTPUT);
  pinMode(LED_OK, OUTPUT);
  pinMode(LED_ONLINE, OUTPUT);
  pinMode(BUZZER, OUTPUT);
  pinMode(BTN_NET, INPUT_PULLUP);
  delay(500);
  Serial.println("# GATEWAY ready: Modbus master on RX18/TX17 at 9600, detection on board");
}

void loop() {
  static uint32_t last = 0;
  pollNetButton();
  updateLeds();
  if (millis() - last < POLL_MS) return;
  last = millis();

  const char* err = readHolding(SLAVE_ID, 0, REG_COUNT, regs);
  if (err[0]) {
    failRun++;
    Serial.printf("# poll failed: %s\n", err);
    if (failRun >= COMM_FAILS && !commLost) {
      commLost = true;
      char msg[100];
      snprintf(msg, sizeof msg, "Inverter stopped answering (%s). Check the RS485 cable and inverter power.", err);
      raiseAlert("critical", msg);
    }
    return;
  }
  failRun = 0;
  if (commLost) { commLost = false; clearAlert("Inverter answering again"); }
  analyse();
}
