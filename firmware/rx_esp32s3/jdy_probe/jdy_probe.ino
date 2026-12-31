// JDY-31B/JDY-29 UART probe v3:
//  - hardware: ESP32-S3 core board HW-678A/HW-678B; serial/flashing on COM6
//    (CH343 USB-UART, UART0 output build); COM3 was native USB build only
//  - wireless module: JDY-31B 6-pin carrier (actual firmware reports
//    JDY-29-V1.3, BLE-only, no SPP); wiring GPIO17 -> JDY RXD, GPIO18 <- JDY TXD,
//    GND common; JDY carrier VCC MUST be 5V (3.3V does not boot), IO 3.3V
//  - check RX idle level
//  - try several command wordings at 9600 (CRLF, CR-only, LF-only, no EOL), including
//    JDY-31 classic commands (AT+VERSION / AT+BAUD / ...) and seller commands
//    (AT+STAT / AT+BLEEN1)
//  - scan parity (8N1/8E1/8O1) and common baud rates
//  - then enter 9600 bridge mode (rx internal pull is enabled BEFORE begin();
//    never call pinMode() on the RX pin afterwards, or the UART mux is cleared)
#include <Arduino.h>

static const int TX_PIN = 17;
static const int RX_PIN = 18;

static void printHex(const String &s) {
  for (size_t i = 0; i < s.length(); i++) {
    Serial.printf("%02X ", (uint8_t)s[i]);
  }
  Serial.println();
}

static String sendCmd(const char *cmd, unsigned long waitMs = 400) {
  String resp;
  Serial1.print(cmd);
  Serial1.flush();
  uint32_t t0 = millis();
  while (millis() - t0 < waitMs) {
    while (Serial1.available()) {
      int c = Serial1.read();
      if (c >= 0) resp += (char)c;
    }
  }
  return resp;
}

static void report(const char *cmd, const String &resp) {
  Serial.printf("%-14s -> %u bytes: ", cmd, (unsigned)resp.length());
  if (resp.length() == 0) {
    Serial.println("(none)");
  } else {
    Serial.print("text=");
    for (size_t i = 0; i < resp.length(); i++) {
      char c = resp[i];
      Serial.print(c >= 32 && c < 127 ? c : '.');
    }
    Serial.print(" hex=");
    printHex(resp);
  }
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println();
  Serial.println("=== JDY-31B/JDY-29 probe v3 (TX=GPIO17, RX=GPIO18) ===");

  pinMode(RX_PIN, INPUT_PULLUP);
  delay(10);
  Serial.printf("RX GPIO18 level (pull-up, UART detached): %d\n", digitalRead(RX_PIN));
  pinMode(RX_PIN, INPUT);
  pinMode(TX_PIN, OUTPUT);
  Serial.printf("RX GPIO18 level (plain input): %d\n", digitalRead(RX_PIN));

  // 1) command wording scan at 9600
  Serial.println("--- 9600 command scan ---");
  Serial1.enableRxInternalPull(true);  // must be before begin()
  Serial1.begin(9600, SERIAL_8N1, RX_PIN, TX_PIN);
  delay(100);
  const char *cmds[] = {
    "AT\r\n",
    "AT+VERSION\r\n",
    "AT+BAUD\r\n",
    "AT+NAME\r\n",
    "AT+LADDR\r\n",
    "AT+PIN\r\n",
    "AT+ENLOG\r\n",
    "AT+STAT\r\n",
    "AT+BLEEN1\r\n",
    "AT+BLEEN1?\r\n",
    "at\r\n",
    "AT\r",
    "AT\n",
  };
  for (size_t i = 0; i < sizeof(cmds) / sizeof(cmds[0]); i++) {
    String resp = sendCmd(cmds[i], 450);
    report(cmds[i], resp);
  }
  // no-line-ending variant
  {
    String resp = sendCmd("AT", 400);
    report("AT(no eol)", resp);
  }
  Serial1.end();
  delay(100);

  // 2) parity scan at 9600
  Serial.println("--- 9600 parity scan ---");
  const uint32_t parityCfg[] = {SERIAL_8N1, SERIAL_8E1, SERIAL_8O1};
  const char *parityName[] = {"8N1", "8E1", "8O1"};
  for (size_t i = 0; i < 3; i++) {
    Serial1.enableRxInternalPull(true);
    Serial1.begin(9600, parityCfg[i], RX_PIN, TX_PIN);
    delay(80);
    String r1 = sendCmd("AT\r\n", 350);
    String r2 = sendCmd("AT+VERSION\r\n", 350);
    Serial.printf("[9600 %s] AT: %uB | AT+VERSION: %uB\n",
                  parityName[i], (unsigned)r1.length(), (unsigned)r2.length());
    if (r1.length()) { Serial.print("  AT hex: "); printHex(r1); }
    if (r2.length()) { Serial.print("  VERSION hex: "); printHex(r2); }
    Serial1.end();
    delay(80);
  }

  // 3) baud scan with AT and AT+VERSION
  const unsigned long bauds[] = {9600, 115200, 57600, 38400, 19200, 4800, 128000, 230400};
  Serial.println("--- baud scan ---");
  for (size_t i = 0; i < sizeof(bauds) / sizeof(bauds[0]); i++) {
    unsigned long baud = bauds[i];
    Serial1.enableRxInternalPull(true);
    Serial1.begin(baud, SERIAL_8N1, RX_PIN, TX_PIN);
    delay(80);
    String r1 = sendCmd("AT\r\n", 300);
    String r2 = sendCmd("AT+VERSION\r\n", 300);
    Serial.printf("[baud %lu] AT: %uB %s | AT+VERSION: %uB %s\n",
                  baud, (unsigned)r1.length(),
                  r1.length() ? "" : "(none)",
                  (unsigned)r2.length(),
                  r2.length() ? "" : "(none)");
    if (r1.length()) { Serial.print("  AT hex: "); printHex(r1); }
    if (r2.length()) { Serial.print("  VERSION hex: "); printHex(r2); }
    Serial1.end();
    delay(80);
  }

  Serial.println("=== probe done; entering 9600 bridge mode ===");
  Serial1.enableRxInternalPull(true);  // must be before begin()
  Serial1.begin(9600, SERIAL_8N1, RX_PIN, TX_PIN);
  // Do NOT call pinMode() here: it detaches GPIO18 from UART1 RX.
}

void loop() {
  if (Serial.available()) {
    while (Serial.available()) {
      Serial1.write((uint8_t)Serial.read());
    }
    Serial1.flush();
  }
  while (Serial1.available()) {
    int c = Serial1.read();
    if (c >= 0) Serial.write((uint8_t)c);
  }
  delay(1);
}
