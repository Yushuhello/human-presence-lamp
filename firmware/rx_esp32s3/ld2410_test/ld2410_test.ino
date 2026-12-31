// ld2410_test.ino — M2 模块单测：用 ESP32-S3 读取 HLK-LD2410C 上报帧（256000 8N1）
//
// 临时接线（先断电再改线；测完可恢复 JDY-29 接线）：
//   LD2410C UART_TX  → ESP32-S3 GPIO18 (UART1 RX)
//   LD2410C UART_RX  → ESP32-S3 GPIO17 (UART1 TX)
//   LD2410C VCC      → 5V（必须 5V，供电能力 >200mA）
//   LD2410C GND      → GND（共地）
//   LD2410C OUT      → 悬空
//   （JDY-29 的 GPIO17/18 两根线先拔掉，避免与雷达 TX 抢线）
//
// 串口：COM6（CH343，115200，UART0 输出构建 USBMode=default,CDCOnBoot=default,UploadMode=default）
// 帧格式：F4 F3 F2 F1 | len(2B LE) | data(len) | F8 F7 F6 F5
// 普通模式 data 类型 0x02（13B）：02 AA state distM energyM distS energyS detect 55 00

static const uint8_t RADAR_RX_PIN = 18;  // ESP32-S3 RX <- LD2410C UART_TX
static const uint8_t RADAR_TX_PIN = 17;  // ESP32-S3 TX -> LD2410C UART_RX
static const uint32_t RADAR_BAUD = 256000;
static const size_t BUF_SZ = 512;
static uint8_t buf[BUF_SZ];
static size_t bufLen = 0;

static uint32_t totalBytes = 0;
static uint32_t totalFrames = 0;
static uint32_t validFrames = 0;
static uint32_t badTail = 0;
static uint32_t lastFrameMs = 0;

static String hexBytes(const uint8_t *p, size_t n) {
  String s;
  s.reserve(n * 3);
  char tmp[4];
  for (size_t i = 0; i < n; i++) {
    snprintf(tmp, sizeof(tmp), "%02X ", p[i]);
    s += tmp;
  }
  return s;
}

static void handleFrame(const uint8_t *payload, uint16_t dlen, const uint8_t *raw, size_t rawLen) {
  totalFrames++;
  lastFrameMs = millis();
  Serial.printf("FRAME #%lu len=%u raw(%u): %s\n", (unsigned long)totalFrames,
                (unsigned)dlen, (unsigned)rawLen, hexBytes(raw, rawLen).c_str());

  if (dlen >= 13 && payload[0] == 0x02 && payload[1] == 0xAA && payload[11] == 0x55 && payload[12] == 0x00) {
    uint8_t state = payload[2];
    uint16_t distM = (uint16_t)payload[3] | ((uint16_t)payload[4] << 8);
    uint8_t energyM = payload[5];
    uint16_t distS = (uint16_t)payload[6] | ((uint16_t)payload[7] << 8);
    uint8_t energyS = payload[8];
    uint16_t detect = (uint16_t)payload[9] | ((uint16_t)payload[10] << 8);
    const char *stateStr = (state == 0) ? "NONE" : (state == 1) ? "MOVING" : (state == 2) ? "STATIC" : (state == 3) ? "BOTH" : "?";
    validFrames++;
    Serial.printf("  RADAR state=%u(%s) motion=%ucm/%u static=%ucm/%u detect=%ucm\n",
                  (unsigned)state, stateStr, (unsigned)distM, (unsigned)energyM,
                  (unsigned)distS, (unsigned)energyS, (unsigned)detect);
  } else if (dlen >= 1 && payload[0] == 0x01) {
    Serial.printf("  ENGINEERING frame type=0x01 (ignored for basic parse)\n");
  } else {
    Serial.printf("  other payload first=0x%02X (len=%u)\n", dlen ? payload[0] : 0, (unsigned)dlen);
  }
}

static void parseBuffer() {
  while (true) {
    // 找帧头 F4 F3 F2 F1
    size_t i = 0;
    while (i + 4 <= bufLen) {
      if (buf[i] == 0xF4 && buf[i + 1] == 0xF3 && buf[i + 2] == 0xF2 && buf[i + 3] == 0xF1) break;
      i++;
    }
    if (i > 0) {
      memmove(buf, buf + i, bufLen - i);
      bufLen -= i;
    }
    if (bufLen < 6) return;
    uint16_t dlen = (uint16_t)buf[4] | ((uint16_t)buf[5] << 8);
    if (dlen > 400) {  // 非法长度，丢弃 1 字节重新同步
      memmove(buf, buf + 1, bufLen - 1);
      bufLen--;
      continue;
    }
    size_t total = 6 + (size_t)dlen + 4;
    if (bufLen < total) return;
    bool tailOk = (buf[total - 4] == 0xF8 && buf[total - 3] == 0xF7 &&
                   buf[total - 2] == 0xF6 && buf[total - 1] == 0xF5);
    if (!tailOk) {
      badTail++;
      memmove(buf, buf + 1, bufLen - 1);
      bufLen--;
      continue;
    }
    handleFrame(buf + 6, dlen, buf, total);
    memmove(buf, buf + total, bufLen - total);
    bufLen -= total;
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println();
  Serial.println("=================================================================");
  Serial.println("LD2410C UART frame test (M2) — ESP32-S3 UART1 256000 8N1");
  Serial.println("=================================================================");
  Serial.printf("UART1: RX=GPIO%u <- LD2410C UART_TX | TX=GPIO%u -> LD2410C UART_RX\n",
                (unsigned)RADAR_RX_PIN, (unsigned)RADAR_TX_PIN);
  Serial.println("Power: LD2410C VCC=5V (>200mA), GND common, OUT floating; unplug JDY wires from GPIO17/18");
  Serial1.begin(RADAR_BAUD, SERIAL_8N1, RADAR_RX_PIN, RADAR_TX_PIN);
  lastFrameMs = millis();
}

void loop() {
  while (Serial1.available()) {
    int c = Serial1.read();
    if (c < 0) break;
    totalBytes++;
    if (bufLen < BUF_SZ) {
      buf[bufLen++] = (uint8_t)c;
    } else {
      // 缓冲满：丢最旧 1 字节，避免卡死
      memmove(buf, buf + 1, BUF_SZ - 1);
      buf[BUF_SZ - 1] = (uint8_t)c;
    }
    parseBuffer();
  }

  static uint32_t lastStatusMs = 0;
  uint32_t now = millis();
  if (now - lastStatusMs >= 3000) {
    lastStatusMs = now;
    if (lastFrameMs != 0 && now - lastFrameMs > 3000) lastFrameMs = 0;  // 标记无帧
    Serial.printf("STATUS: rxBytes=%lu frames=%lu valid=%lu badTail=%lu lastFrameMs=%lu\n",
                  (unsigned long)totalBytes, (unsigned long)totalFrames,
                  (unsigned long)validFrames, (unsigned long)badTail,
                  (unsigned long)(lastFrameMs == 0 ? 0 : now - lastFrameMs));
    if (totalBytes == 0) {
      Serial.println("  no UART bytes yet — check radar VCC=5V/GND/TX->GPIO18, and that JDY wires are removed from GPIO17/18");
    }
  }
  delay(1);
}
