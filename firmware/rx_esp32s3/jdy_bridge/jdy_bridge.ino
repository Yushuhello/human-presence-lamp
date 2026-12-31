/*
 * ESP32-S3 USB <-> JDY-31B 6-pin carrier UART bridge
 *
 * Purpose: use the ESP32-S3 core board HW-678A/HW-678B as a USB-to-UART adapter
 * to configure and test the wireless module when no dedicated USB-TTL dongle is
 * available. Wireless module: JDY-31B 6-pin carrier (actual firmware reports
 * JDY-29-V1.3, BLE 5.2 pure BLE pass-through, no SPP; the seller's "JDY-31B
 * BLE5.2+SPP" does not match the actual hardware).
 *
 * Wiring (ESP32-S3 core board HW-678A/HW-678B -> JDY-31B 6-pin carrier):
 *   ESP32 5V        -> JDY VCC   (board accepts 3.6-6V, typical 5V; MUST be 5V, 3.3V does not boot)
 *   ESP32 GND       -> JDY GND
 *   ESP32 GPIO17    -> JDY RXD   (UART1 TX, 3.3V logic)
 *   ESP32 GPIO18    <- JDY TXD   (UART1 RX, 3.3V logic)
 *   ESP32 3V3       ->  JDY EN   (high = enabled / AT mode; unverified, try floating if no reply)
 *   JDY STATE       -> optional, not connected
 *
 * USB serial: 115200 baud via COM6 (CH343 USB-UART, UART0 output build:
 *   USBMode=default, CDCOnBoot=default, UploadMode=default on this machine).
 *   COM3 was used only by the native USB build and is no longer the current port.
 * JDY UART  : 9600 8N1 (factory default; send AT commands as <CR><LF>)
 *   Verified 2026-12-31 at 5V: AT+BAUD=4, AT+NAME=JDY-29, AT+LADDR=29010100032F,
 *   AT+PIN=123456, AT+STAT=0 (not connected); bare AT / AT+BLEEN1 return no reply.
 *
 * The bridge is transparent: bytes from the USB port are forwarded verbatim
 * to JDY RXD, and bytes from JDY TXD are forwarded back to the USB port.
 * Flashing over COM6 (CH343) uses UART0 and does not require disconnecting GPIO17/18.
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

  // Give the host a short window to attach to the USB serial port (COM6 via CH343).
  uint32_t t0 = millis();
  while (!Serial && (millis() - t0 < 3000)) {
    delay(10);
  }

  Serial.println();
  Serial.println("=== ESP32-S3 <-> JDY-31B carrier (JDY-29-V1.3) UART bridge ===");
  Serial.println("USB serial COM6 (CH343) 115200  <->  UART1 9600 8N1");
  Serial.println("GPIO17 (TX) -> JDY RXD | GPIO18 (RX) <- JDY TXD");
  Serial.println("Send AT commands with CRLF (\\r\\n): AT+VERSION / AT+STAT / AT+NAME (bare AT / AT+BLEEN1 get no reply on JDY-29)");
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
  }

  delay(1);
}
