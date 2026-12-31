// radar_bridge.ino — ESP32-S3 原始串口桥：LD2410C <-> USB 串口（COM6）双向透传
//
// 功能：
//   ESP32-S3 UART1 以 256000 8N1 连接 LD2410C，UART0（CH343，COM6）以 256000 8N1
//   把雷达原始字节流原样转发给 PC；同时把 PC 下发的字节原样转发给 LD2410C（可用于
//   后续配置命令）。不打印 banner/状态日志，避免污染二进制帧流。
//
// 接线（先断电再改线）：
//   LD2410C UART_TX → ESP32-S3 GPIO18 (UART1 RX)
//   LD2410C UART_RX → ESP32-S3 GPIO17 (UART1 TX)
//   LD2410C VCC     → 5V（必须 5V，供电能力 >200mA）
//   LD2410C GND     → GND（共地）
//   LD2410C OUT     → 悬空
//   （JDY-29 若还接着 GPIO17/18，请先拔掉避免抢线）
//
// 构建（FQBN：esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,UploadMode=default）：
//   arduino-cli compile \
//     --fqbn esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,UploadMode=default \
//     firmware/rx_esp32s3/radar_bridge
//
// 上传（ESP32-S3 通过 CH343 接 COM6；本机 arduino-cli 配置示例）：
//   arduino-cli upload -p COM6 \
//     --fqbn esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,UploadMode=default \
//     firmware/rx_esp32s3/radar_bridge
//   （若自动复位失败，按住 BOOT 再点 RST 进入下载模式后重试）
//
// PC 端：
//   上位机打开 COM6 @ 256000 8N1，读取到的即为 LD2410C 原始上报帧：
//   F4 F3 F2 F1 | len(2B LE) | data(len) | F8 F7 F6 F5

#include <Arduino.h>

static const uint8_t RADAR_RX_PIN = 18;  // ESP32-S3 UART1 RX <- LD2410C UART_TX
static const uint8_t RADAR_TX_PIN = 17;  // ESP32-S3 UART1 TX -> LD2410C UART_RX
static const uint32_t BRIDGE_BAUD = 256000;
static const size_t BLOCK_SIZE = 512;

static uint8_t radarToPc[BLOCK_SIZE];
static uint8_t pcToRadar[BLOCK_SIZE];

// 非阻塞地把 src 当前可读字节收集到一个 512B 块再整块写入 dst。
static size_t pump(Stream &src, Stream &dst, uint8_t *buf) {
  size_t n = 0;
  while (n < BLOCK_SIZE && src.available() > 0) {
    int c = src.read();
    if (c < 0) break;
    buf[n++] = (uint8_t)c;
  }
  if (n > 0) {
    dst.write(buf, n);
  }
  return n;
}

void setup() {
  Serial.begin(BRIDGE_BAUD);
  Serial1.begin(BRIDGE_BAUD, SERIAL_8N1, RADAR_RX_PIN, RADAR_TX_PIN);
}

void loop() {
  pump(Serial1, Serial, radarToPc);   // 雷达 -> PC
  pump(Serial, Serial1, pcToRadar);   // PC -> 雷达
  delay(0);
}
