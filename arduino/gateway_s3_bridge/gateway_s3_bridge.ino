/*
  SolarFleet demo: ESP32-S3 Modbus gateway (bench version)
  --------------------------------------------------------
  Reads the inverter over Modbus RTU every 2 s and passes each reading to the
  Raspberry Pi as one JSON line, over Wi-Fi (UDP port 5005) AND over USB at the same time,
  so a USB cable still works as a fallback. The Pi ignores the second copy of a reading.

  Wi-Fi: put your hotspot name and password in WIFI_SSID / WIFI_PASS below (2.4 GHz only).
  The S3 finds the Pi by itself: it looks up PI_HOSTNAME.local, and if that fails it
  broadcasts to everyone on the hotspot, which the Pi also hears. Set PI_IP to force an address.

  No libraries needed. Board: "ESP32S3 Dev Module". Works on arduino-esp32 2.x and 3.x.
  Plug the Pi into the same USB port you upload through.
  If the Pi sees nothing, flip Tools > "USB CDC On Boot" (Enabled for the port
  marked USB, Disabled for the port marked COM/UART) and upload again.

  Wiring to the WROOM inverter simulator (short bench link, no MAX485):
    S3 GPIO18 (RX)  <-  WROOM GPIO17 (TX2)
    S3 GPIO17 (TX)  ->  WROOM GPIO16 (RX2)
    S3 GND          ->  WROOM GND
  For a real inverter, put a MAX485 / RS485 module between these pins and the A/B wires.

  Output lines:
    {"src":"s3","inv":"INV-01","seq":12,"status":1,"irr":860,"temp":46.6,"v":[...],"i":[...]}
    {"src":"s3","inv":"INV-01","err":"timeout"}       when the inverter does not answer
  Lines starting with # are human-readable logs (the Pi ignores them).
*/
#include <Arduino.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <ESPmDNS.h>

// ------------------------------------------------ edit these three lines
#define WIFI_SSID    "your-hotspot-name"
#define WIFI_PASS    "your-hotspot-password"
#define PI_HOSTNAME  "solarpi"        // the Pi's hostname (without .local)
#define PI_IP        ""               // optional, e.g. "192.168.43.20" to skip the lookup
#define UDP_PORT     5005

#define INVERTER_ID  "INV-01"
#define SLAVE_ID     1
#define MB_BAUD      9600
#define MB_RX_PIN    18
#define MB_TX_PIN    17
#define NUM_STRINGS  6
#define FIRST_REG    0
#define REG_COUNT    (10 + 2 * NUM_STRINGS)   // registers 0..21
#define POLL_MS      2000
#define TIMEOUT_MS   500

HardwareSerial MB(1);
uint16_t regs[REG_COUNT];
WiFiUDP udp;
IPAddress piAddr;                 // 0.0.0.0 = not found yet, so broadcast
bool wifiAnnounced = false;
char line[400];

void wifiTask() {
  static uint32_t lastLookup = 0;
  if (WiFi.status() != WL_CONNECTED) {
    if (wifiAnnounced) { Serial.println("# Wi-Fi lost, retrying (USB still works)"); wifiAnnounced = false; }
    return;
  }
  if (!wifiAnnounced) {
    wifiAnnounced = true;
    Serial.printf("# Wi-Fi connected to %s, S3 address %s\n", WIFI_SSID, WiFi.localIP().toString().c_str());
    MDNS.begin("solarfleet-s3");
    lastLookup = 0;
    piAddr = IPAddress(0, 0, 0, 0);
  }
  if (strlen(PI_IP) && piAddr == IPAddress(0, 0, 0, 0)) {
    piAddr.fromString(PI_IP);
    Serial.printf("# sending to the Pi at %s (set by PI_IP)\n", PI_IP);
  }
  if (piAddr == IPAddress(0, 0, 0, 0) && (lastLookup == 0 || millis() - lastLookup > 30000)) {
    lastLookup = millis();
    IPAddress a = MDNS.queryHost(PI_HOSTNAME, 1500);
    if (a != IPAddress(0, 0, 0, 0)) {
      piAddr = a;
      Serial.printf("# found the Pi: %s.local = %s\n", PI_HOSTNAME, a.toString().c_str());
    } else {
      Serial.printf("# %s.local not found, broadcasting to the whole hotspot instead\n", PI_HOSTNAME);
    }
  }
}

// Send one JSON line over USB and, when connected, over Wi-Fi.
void sendLine() {
  Serial.println(line);
  if (WiFi.status() != WL_CONNECTED) return;
  IPAddress to = piAddr;
  if (to == IPAddress(0, 0, 0, 0)) to = IPAddress(255, 255, 255, 255);
  udp.beginPacket(to, UDP_PORT);
  udp.write((const uint8_t*)line, strlen(line));
  udp.endPacket();
}

uint16_t crc16(const uint8_t* buf, int len) {
  uint16_t crc = 0xFFFF;
  for (int i = 0; i < len; i++) {
    crc ^= buf[i];
    for (int b = 0; b < 8; b++) crc = (crc & 1) ? (crc >> 1) ^ 0xA001 : crc >> 1;
  }
  return crc;
}

void setLed(uint8_t r, uint8_t g, uint8_t b) {
#ifdef RGB_BUILTIN
  neopixelWrite(RGB_BUILTIN, r, g, b);   // on-board RGB LED of the S3 DevKit
#else
  (void)r; (void)g; (void)b;
#endif
}

// Returns "" on success, or a short error code.
const char* readHolding(uint8_t slave, uint16_t start, uint16_t qty, uint16_t* out) {
  uint8_t req[8] = {slave, 3, (uint8_t)(start >> 8), (uint8_t)start, (uint8_t)(qty >> 8), (uint8_t)qty};
  uint16_t c = crc16(req, 6);
  req[6] = c & 0xFF; req[7] = c >> 8;
  while (MB.available()) MB.read();          // drop any stale bytes
  MB.write(req, 8);
  MB.flush();

  const int expected = 5 + 2 * qty;
  uint8_t resp[5 + 2 * 64];
  int n = 0;
  uint32_t t0 = millis();
  while (millis() - t0 < TIMEOUT_MS && n < expected) {
    if (MB.available()) {
      resp[n++] = MB.read();
      if (n == 5 && (resp[1] & 0x80)) break;   // exception reply is only 5 bytes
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

void setup() {
  Serial.begin(115200);
  MB.begin(MB_BAUD, SERIAL_8N1, MB_RX_PIN, MB_TX_PIN);
  setLed(0, 0, 20);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  delay(500);
  Serial.println("# SolarFleet S3 gateway ready: Modbus master on RX18/TX17 at 9600");
}

void loop() {
  static uint32_t last = 0;
  wifiTask();
  if (millis() - last < POLL_MS) return;
  last = millis();

  const char* err = readHolding(SLAVE_ID, FIRST_REG, REG_COUNT, regs);
  if (err[0]) {
    snprintf(line, sizeof(line), "{\"src\":\"s3\",\"inv\":\"%s\",\"err\":\"%s\"}", INVERTER_ID, err);
    sendLine();
    setLed(30, 0, 0);
    return;
  }
  int n = regs[1];
  if (n < 1 || n > NUM_STRINGS) n = NUM_STRINGS;
  int len = snprintf(line, sizeof(line), "{\"src\":\"s3\",\"inv\":\"%s\",\"seq\":%u,\"status\":%u,\"irr\":%u,\"temp\":%.1f,\"v\":[",
                     INVERTER_ID, regs[5], regs[0], regs[2], regs[3] / 10.0f);
  for (int k = 0; k < n; k++) len += snprintf(line + len, sizeof(line) - len, "%s%.1f", k ? "," : "", regs[10 + 2 * k] / 10.0f);
  len += snprintf(line + len, sizeof(line) - len, "],\"i\":[");
  for (int k = 0; k < n; k++) len += snprintf(line + len, sizeof(line) - len, "%s%.2f", k ? "," : "", regs[11 + 2 * k] / 100.0f);
  snprintf(line + len, sizeof(line) - len, "]}");
  sendLine();
  setLed(0, 25, 0);
  delay(60);
  setLed(0, 0, 0);
}
