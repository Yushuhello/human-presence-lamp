/*
 * ESP32-S3 USB-CDC <-> JDY-31B UART bridge
 *
 * Purpose: use the ESP32-S3-DevKitC-1 as a USB-to-UART adapter to configure
 * and test a JDY-31B module when no dedicated USB-TTL dongle is available.
 *
 * Wiring (ESP32-S3-DevKitC-1 -> JDY-31B 6-pin carrier):
 *   ESP32 5V        -> JDY VCC   (board accepts 3.6-6V, typical 5V)
 *   ESP32 GND       -> JDY GND
 *   ESP32 GPIO17    -> JDY RXD   (UART1 TX, 3.3V logic)
 *   ESP32 GPIO18    <- JDY TXD   (UART1 RX, 3.3V logic)
 *   ESP32 3V3       -/-> JDY EN  (leave EN floating = enabled)
 *   JDY STATE       -> optional, not connected
 *
 * USB serial: 115200 baud (native USB Serial/JTAG, COM3 on this machine)
 * JDY UART  : 9600 8N1 (factory default; send AT commands as <CR><LF>)
 *
 * The bridge is transparent: bytes from the USB port are forwarded verbatim
 * to JDY RXD, and bytes from JDY TXD are forwarded back to the USB port.
 * Flashing over native USB does not require disconnecting GPIO17/18.
 */

#include <HardwareSerial.h>

static const int JDY_TX_PIN = 17; // ESP32-S3 TX -> JDY RXD
static const int JDY_RX_PIN = 18; // ESP32-S3 RX <- JDY TXD
static const uint32_t JDY_BAUD = 9600;
static const uint32_t USB_BAUD = 115200;

HardwareSerial JDY(1);

void setup() {
  Serial.begin(USB_BAUD);
  JDY.begin(JDY_BAUD, SERIAL_8N1, JDY_RX_PIN, JDY_TX_PIN);

  // Give the host a short window to attach to the native USB CDC port.
  uint32_t t0 = millis();
  while (!Serial && (millis() - t0 < 3000)) {
    delay(10);
  }

  Serial.println();
  Serial.println("=== ESP32-S3 <-> JDY-31B UART bridge ===");
  Serial.println("USB-CDC 115200  <->  UART1 9600 8N1");
  Serial.println("GPIO17 (TX) -> JDY RXD | GPIO18 (RX) <- JDY TXD");
  Serial.println("Send AT commands with CRLF (\\r\\n): AT / AT+STAT / AT+BLEEN1");
  Serial.flush();
}

void loop() {
  // USB -> JDY
  uint8_t buf[256];
  size_t n = 0;
  while (Serial.available() && n < sizeof(buf)) {
    buf[n++] = (uint8_t)Serial.read();
  }
  if (n > 0) {
    JDY.write(buf, n);
    JDY.flush();
  }

  // JDY -> USB
  size_t m = 0;
  while (JDY.available() && m < sizeof(buf)) {
    buf[m++] = (uint8_t)JDY.read();
  }
  if (m > 0) {
    Serial.write(buf, m);
    Serial.flush();
  }

  delay(1);
}
