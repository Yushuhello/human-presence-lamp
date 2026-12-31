/*
 * ESP32-S3 UART1 internal-loopback diagnostic
 *
 * Board    : ESP32-S3 core board HW-678A/HW-678B.
 * USB serial: COM6 (CH343 USB-UART, UART0 output build: USBMode=default,
 *              CDCOnBoot=default, UploadMode=default, 115200). COM3 was used
 *              only by the native USB build and is no longer the current port.
 * Wiring   : UART1 GPIO17 (TX) -> JDY RXD, GPIO18 (RX) <- JDY TXD, GND common;
 *              JDY-31B carrier (actual firmware JDY-29-V1.3, BLE-only, no SPP)
 *              VCC MUST be 5V (3.3V does not boot), IO 3.3V.
 *
 * Enables the ESP32-S3 UART1 hardware loopback (TX internally wired to RX),
 * so bytes sent from the USB serial port should come straight back to USB.
 * Use this to verify the USB <-> UART1 bridge path without any external wiring.
 *
 * Hardware loopback via driver/uart.h: uart_set_loop_back(UART_NUM_1, true)
 */

#include <HardwareSerial.h>
#include "driver/uart.h"

static const int JDY_TX_PIN = 17;
static const int JDY_RX_PIN = 18;
static const uint32_t JDY_BAUD = 9600;

HardwareSerial JDY(1);

void setup() {
  Serial.begin(115200);
  JDY.begin(JDY_BAUD, SERIAL_8N1, JDY_RX_PIN, JDY_TX_PIN);
  uart_set_loop_back(UART_NUM_1, true);

  uint32_t t0 = millis();
  while (!Serial && (millis() - t0 < 3000)) delay(10);

  Serial.println();
  Serial.println("=== ESP32-S3 UART1 internal loopback test ===");
  Serial.println("UART1 9600 8N1 on GPIO17(TX)/GPIO18(RX), loop_back enabled");
  Serial.println("Type anything; it should echo back from UART1.");
  Serial.flush();
}

void loop() {
  uint8_t buf[256];
  size_t n = 0;
  while (Serial.available() && n < sizeof(buf)) buf[n++] = (uint8_t)Serial.read();
  if (n > 0) {
    JDY.write(buf, n);
    JDY.flush();
  }
  size_t m = 0;
  while (JDY.available() && m < sizeof(buf)) buf[m++] = (uint8_t)JDY.read();
  if (m > 0) {
    Serial.write(buf, m);
    Serial.flush();
  }
  delay(1);
}
