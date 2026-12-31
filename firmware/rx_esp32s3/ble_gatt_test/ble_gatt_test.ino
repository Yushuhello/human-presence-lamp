/*
 * ble_gatt_test.ino — ESP32-S3 BLE Central / GATT 连接测试（对 JDY-29）
 *
 * 目的（M2 下一步）：
 *   1. 扫描到 JDY-29（29:01:01:00:03:2f），建立 BLE 连接；
 *   2. discoverServices()，打印全部服务/特征/UUID/属性，确认 FFE0 / FFE1 是否真实存在；
 *   3. 订阅 Notify；从 UART1（GPIO17→JDY RXD）发 11 字节应用帧，看 ESP32 是否通过
 *      GATT Notify 收回同样字节（验证 JDY UART→BLE 方向）；
 *   4. 通过 GATT Write 写 11 字节帧，看 UART1（GPIO18←JDY TXD）是否输出（验证
 *      BLE→JDY UART 方向）。
 *
 * 硬件：ESP32-S3 核心板 HW-678A/HW-678B；串口/烧录 COM6（CH343 USB-UART，
 *   UART0 输出构建：USBMode=default, CDCOnBoot=default, UploadMode=default，115200）。
 *   无线模块：6 针载板（实物固件 JDY-29-V1.3，BLE 5.2 纯 BLE，无 SPP）；
 *   载板 VCC 必须 5V（3.6–6V，3.3V 不启动），IO 3.3V；
 *   接线：GPIO17(UART1 TX)→JDY RXD，GPIO18(UART1 RX)←JDY TXD，GND 共地。
 *
 * 参考：Arduino-ESP32 core 4.0.0 新 BLE API（libraries/BLE/examples/Client）。
 */
#include <Arduino.h>
#include <BLE.h>

static const char *TARGET_NAME = "JDY-29";
static const char *TARGET_ADDR = "29:01:01:00:03:2f";
static const uint16_t TARGET_SVC16 = 0xFFE0;
static const uint16_t TARGET_CHR16 = 0xFFE1;
static const uint32_t SCAN_MS = 6000;

static const BLEUUID SVC_UUID(TARGET_SVC16);
static const BLEUUID CHR_UUID(TARGET_CHR16);

static BLEClient client;
static bool g_connected = false;
static bool g_testDone = false;

// ---------------- Notify 队列（回调里只入队，不打印） ----------------
static constexpr size_t NOTIFY_SLOTS = 16;
struct NotifyItem {
  uint32_t ms;
  uint16_t len;
  uint8_t data[64];
};
static NotifyItem g_notifyQ[NOTIFY_SLOTS];
static volatile uint8_t g_notifyHead = 0;
static volatile uint8_t g_notifyTail = 0;
static portMUX_TYPE g_notifyMux = portMUX_INITIALIZER_UNLOCKED;
static volatile uint32_t g_notifyCount = 0;

static bool containsText(const uint8_t *data, size_t len, const char *needle) {
  size_t n = strlen(needle);
  if (n == 0 || len < n) return false;
  for (size_t i = 0; i + n <= len; i++) {
    if (memcmp(data + i, needle, n) == 0) return true;
  }
  return false;
}

static String toHex(const uint8_t *data, size_t len) {
  static const char *hex = "0123456789ABCDEF";
  String s;
  s.reserve(len * 3);
  for (size_t i = 0; i < len; i++) {
    if (i) s += ' ';
    s += hex[data[i] >> 4];
    s += hex[data[i] & 0x0F];
  }
  return s;
}

static uint8_t crc8(const uint8_t *data, size_t len) {
  uint8_t crc = 0x00;  // poly 0x07, init 0x00（与 tools/protocol.py 一致）
  for (size_t i = 0; i < len; i++) {
    crc ^= data[i];
    for (int b = 0; b < 8; b++) {
      crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x07) : (uint8_t)(crc << 1);
    }
  }
  return crc;
}

// 11 字节应用层帧：A5 5A | 01 | Seq | State | DistL DistH | MovE | StaE | Flags | CRC8
static void buildFrame(uint8_t out[11], uint8_t seq, uint8_t state, uint16_t dist,
                       uint8_t movE, uint8_t staE, uint8_t flags) {
  out[0] = 0xA5;
  out[1] = 0x5A;
  out[2] = 0x01;
  out[3] = seq;
  out[4] = state;
  out[5] = (uint8_t)(dist & 0xFF);
  out[6] = (uint8_t)(dist >> 8);
  out[7] = movE;
  out[8] = staE;
  out[9] = flags;
  out[10] = crc8(out + 2, 8);
}

// 回调运行在 BLE 协议栈任务：禁止阻塞 GATT 调用，只拷贝入队
static void onNotify(BLERemoteCharacteristic &chr, const uint8_t *data, size_t len,
                     BLESubscription kind) {
  (void)chr;
  NotifyItem item{};
  item.ms = (uint32_t)millis();
  item.len = (uint16_t)(len > sizeof(item.data) ? sizeof(item.data) : len);
  if (data && item.len) {
    memcpy(item.data, data, item.len);
  }
  portENTER_CRITICAL(&g_notifyMux);
  uint8_t next = (uint8_t)((g_notifyHead + 1) % NOTIFY_SLOTS);
  if (next != g_notifyTail) {
    g_notifyQ[g_notifyHead] = item;
    g_notifyHead = next;
  }
  g_notifyCount++;
  portEXIT_CRITICAL(&g_notifyMux);
  (void)kind;
}

// 打印并消费队列中待处理的 Notify，返回本轮打印条数
static int drainNotify() {
  int printed = 0;
  while (true) {
    NotifyItem item;
    bool has = false;
    portENTER_CRITICAL(&g_notifyMux);
    if (g_notifyHead != g_notifyTail) {
      item = g_notifyQ[g_notifyTail];
      g_notifyTail = (uint8_t)((g_notifyTail + 1) % NOTIFY_SLOTS);
      has = true;
    }
    portEXIT_CRITICAL(&g_notifyMux);
    if (!has) break;
    Serial.printf("NOTIFY #%lu t=%lums len=%u: %s\n",
                  (unsigned long)g_notifyCount, (unsigned long)item.ms,
                  (unsigned)item.len, toHex(item.data, item.len).c_str());
    printed++;
  }
  return printed;
}

static size_t uartReadAll(uint8_t *buf, size_t cap, uint32_t waitMs) {
  size_t n = 0;
  uint32_t t0 = millis();
  while (millis() - t0 < waitMs) {
    while (Serial1.available() && n < cap) {
      buf[n++] = (uint8_t)Serial1.read();
    }
    delay(5);
  }
  return n;
}

static void describeDevice(const BLEAdvertisedDevice &dev) {
  Serial.printf("ADDR : %s\n", dev.getAddress().toString().c_str());
  Serial.printf("NAME : %s\n", dev.haveName() ? dev.getName().c_str() : "(none)");
  Serial.printf("RSSI : %d dBm\n", (int)dev.getRSSI());
  Serial.printf("ADV  : %u bytes | %s\n", (unsigned)dev.getPayloadLength(),
                dev.getPayload() ? toHex(dev.getPayload(), dev.getPayloadLength()).c_str() : "");
}

static void runTests(BLERemoteCharacteristic &chr) {
  Serial.println();
  Serial.println("=== TEST PHASE 1: UART1(GPIO17) -> JDY-29 -> BLE Notify ===");
  uint8_t frame1[11], frame2[11], frame3[11];
  buildFrame(frame1, 1, 3, 185, 64, 59, 0x01);  // 有人：运动+静止
  buildFrame(frame2, 2, 0, 0, 0, 0, 0x01);     // 无人心跳
  buildFrame(frame3, 3, 2, 120, 0, 42, 0x01);  // 静止有人
  const uint8_t asciiPayload[] = "JDY29-GATT-UART-TEST\r\n";

  uint32_t notifyBefore = g_notifyCount;

  for (int i = 0; i < 3; i++) {
    uint8_t *f = (i == 0) ? frame1 : (i == 1) ? frame2 : frame3;
    Serial1.write(f, 11);
    Serial1.flush();
    Serial.printf("UART1 TX frame%d: %s\n", i + 1, toHex(f, 11).c_str());
    delay(1000);
    drainNotify();
  }
  Serial1.write(asciiPayload, sizeof(asciiPayload) - 1);
  Serial1.flush();
  Serial.printf("UART1 TX ascii(%u): %s\n", (unsigned)(sizeof(asciiPayload) - 1),
                toHex(asciiPayload, sizeof(asciiPayload) - 1).c_str());
  delay(1200);
  drainNotify();
  uint32_t notifyPhase1 = g_notifyCount - notifyBefore;
  Serial.printf("PHASE1 result: notify_received=%lu\n", (unsigned long)notifyPhase1);

  // 清空 UART1 里可能残留的字节
  while (Serial1.available()) (void)Serial1.read();

  Serial.println();
  Serial.println("=== TEST PHASE 2: BLE Write(FFE1) -> JDY-29 -> UART1(GPIO18) ===");
  drainNotify();
  bool withResponse = chr.canWrite();
  BTStatus ws = chr.writeValue(frame1, sizeof(frame1), withResponse);
  Serial.printf("GATT write %u bytes (withResponse=%d): %s\n", (unsigned)sizeof(frame1),
                withResponse ? 1 : 0, ws.toString());
  if (!ws && chr.canWriteNoResponse()) {
    Serial.println("Retrying with write-no-response...");
    ws = chr.writeValue(frame1, sizeof(frame1), false);
    Serial.printf("GATT write (no-response): %s\n", ws.toString());
  }
  uint8_t rx[64] = {0};
  size_t rxn = uartReadAll(rx, sizeof(rx), 2500);
  Serial.printf("UART1 RX after GATT write: %u bytes: %s\n", (unsigned)rxn,
                rxn ? toHex(rx, rxn).c_str() : "");

  // 再做一次 UART→BLE，确认连接仍然正常
  uint32_t before2 = g_notifyCount;
  buildFrame(frame2, 4, 1, 66, 33, 0, 0x01);
  Serial1.write(frame2, 11);
  Serial1.flush();
  Serial.printf("UART1 TX final check: %s\n", toHex(frame2, 11).c_str());
  delay(1000);
  drainNotify();
  Serial.printf("PHASE3 result: notify_received=%lu\n", (unsigned long)(g_notifyCount - before2));

  Serial.println("=== GATT_TEST_DONE ===");
  Serial.printf("SUMMARY: service=FFE0(char FFE1) notify_total=%lu phase1=%lu phase2_uart_rx=%u write=%s\n",
                (unsigned long)g_notifyCount, (unsigned long)notifyPhase1, (unsigned)rxn,
                ws.toString());
}

static bool connectAndTest(const BLEAdvertisedDevice &dev) {
  Serial.println();
  Serial.println("=== CONNECT ===");
  describeDevice(dev);

  client = BLE.createClient();
  if (!client) {
    Serial.println("createClient FAILED");
    return false;
  }

  Serial.printf("Connecting to %s ...\n", dev.getAddress().toString().c_str());
  BTStatus st = client.connect(dev, 8000);
  if (!st) {
    Serial.printf("connect FAILED: %s\n", st.toString());
    return false;
  }
  Serial.println("connect OK");

  st = client.discoverServices();
  if (!st) {
    Serial.printf("discoverServices FAILED: %s\n", st.toString());
    client.disconnect();
    return false;
  }

  auto services = client.getServices();
  Serial.printf("Services discovered: %u\n", (unsigned)services.size());

  BLERemoteCharacteristic dataChr;
  bool haveDataChr = false;
  String dataSvcStr;

  for (auto &svc : services) {
    auto chars = svc.getCharacteristics();
    Serial.printf("SERVICE uuid=%s handle=0x%04X chars=%u\n",
                  svc.getUUID().toString().c_str(), svc.getHandle(), (unsigned)chars.size());
    for (auto &ch : chars) {
      Serial.printf("  CHAR uuid=%s handle=0x%04X read=%d write=%d writeNR=%d notify=%d indicate=%d\n",
                    ch.getUUID().toString().c_str(), ch.getHandle(),
                    ch.canRead() ? 1 : 0, ch.canWrite() ? 1 : 0, ch.canWriteNoResponse() ? 1 : 0,
                    ch.canNotify() ? 1 : 0, ch.canIndicate() ? 1 : 0);
      if (!haveDataChr && svc.getUUID() == SVC_UUID && ch.getUUID() == CHR_UUID) {
        dataChr = ch;
        haveDataChr = true;
        dataSvcStr = svc.getUUID().toString();
        Serial.println("  -> matched FFE0/FFE1 (reference)");
      }
    }
  }

  if (!haveDataChr) {
    Serial.println("WARNING: FFE0/FFE1 not found; falling back to first char with notify/write");
    for (auto &svc : services) {
      auto chars = svc.getCharacteristics();
      for (auto &ch : chars) {
        if (ch.canNotify() || ch.canWrite() || ch.canWriteNoResponse()) {
          dataChr = ch;
          haveDataChr = true;
          dataSvcStr = svc.getUUID().toString();
          Serial.printf("  -> fallback char uuid=%s svc=%s\n",
                        ch.getUUID().toString().c_str(), dataSvcStr.c_str());
          break;
        }
      }
      if (haveDataChr) break;
    }
  }

  if (!haveDataChr) {
    Serial.println("ERROR: no usable characteristic found");
    client.disconnect();
    return false;
  }

  Serial.printf("Selected service=%s char=%s handle=0x%04X\n", dataSvcStr.c_str(),
                dataChr.getUUID().toString().c_str(), dataChr.getHandle());

  BTStatus sub = BTStatus::InvalidState;
  if (dataChr.canNotify()) {
    sub = dataChr.subscribe(BLESubscription::Notify, onNotify);
    Serial.printf("subscribe Notify: %s\n", sub.toString());
  } else if (dataChr.canIndicate()) {
    sub = dataChr.subscribe(BLESubscription::Indicate, onNotify);
    Serial.printf("subscribe Indicate: %s\n", sub.toString());
  } else {
    Serial.println("WARNING: characteristic has neither Notify nor Indicate");
  }

  if (sub) {
    delay(600);  // 等 CCCD 生效
    runTests(dataChr);
    g_testDone = true;
  } else {
    Serial.println("subscribe FAILED; cannot run notify test");
  }

  return true;
}

static void scanAndConnect() {
  Serial.println();
  Serial.println(">>> Scanning 6s for JDY-29 ... (JDY VCC must be 5V)");
  BLEScan scan = BLE.getScan();
  scan.setActiveScan(true);
  scan.setInterval(100);
  scan.setWindow(80);
  scan.setFilterDuplicates(false);
  BLEScan::Results results = scan.startBlocking(SCAN_MS);
  Serial.printf("Scan results: %u\n", (unsigned)results.size());

  BLEAdvertisedDevice target;
  bool found = false;
  for (const BLEAdvertisedDevice &dev : results) {
    String addr = dev.getAddress().toString();
    String nm = dev.haveName() ? dev.getName() : String("(none)");
    bool nameHit = dev.haveName() && dev.getName() == TARGET_NAME;
    bool addrHit = addr.equalsIgnoreCase(TARGET_ADDR);
    bool payloadHit = dev.getPayload() && containsText(dev.getPayload(), dev.getPayloadLength(), TARGET_NAME);
    Serial.printf("  DEV addr=%s name=%s rssi=%d adv=%u payloadHit=%d\n",
                  addr.c_str(), nm.c_str(), (int)dev.getRSSI(), (unsigned)dev.getPayloadLength(),
                  payloadHit ? 1 : 0);
    if (!found && (nameHit || addrHit || payloadHit)) {
      target = dev;
      found = true;
      Serial.printf("FOUND target by %s: %s\n",
                    addrHit ? "addr" : (nameHit ? "name" : "payload"), addr.c_str());
    }
  }
  scan.clearResults();

  if (found) {
    if (connectAndTest(target)) {
      g_connected = true;
    }
  } else {
    Serial.println("JDY-29 not found in this scan");
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println();
  Serial.println("================================================================");
  Serial.println("ESP32-S3 BLE Central / GATT test for JDY-29 (JDY-31B carrier)");
  Serial.println("================================================================");
  Serial.println("UART1: TX=GPIO17 -> JDY RXD, RX=GPIO18 <- JDY TXD, 9600 8N1");
  Serial1.begin(9600, SERIAL_8N1, 18, 17);
  delay(300);

  // 先做一次 AT ping：确认 JDY-29 已上电/在监听 UART（9600 8N1 + CRLF）
  while (Serial1.available()) (void)Serial1.read();
  Serial1.print("AT+VERSION\r\n");
  Serial1.flush();
  uint8_t pingBuf[64] = {0};
  size_t pingLen = 0;
  uint32_t pingT0 = millis();
  while (millis() - pingT0 < 1500) {
    while (Serial1.available() && pingLen < sizeof(pingBuf)) pingBuf[pingLen++] = (uint8_t)Serial1.read();
    delay(5);
  }
  Serial.printf("UART1 AT ping (AT+VERSION): %u bytes: %s\n", (unsigned)pingLen,
                pingLen ? toHex(pingBuf, pingLen).c_str() : "(no reply)");

  BTStatus st = BLE.begin("LampGattTest");
  if (!st) {
    Serial.printf("BLE.begin FAILED: %s\n", st.toString());
    while (true) delay(1000);
  }
  Serial.println("BLE init OK; target JDY-29 29:01:01:00:03:2f; reference FFE0/FFE1");
}

void loop() {
  if (!g_connected) {
    scanAndConnect();
    if (!g_connected) {
      delay(2000);
    }
    return;
  }

  if (!client || !client.isConnected()) {
    Serial.println("EVENT: BLE disconnected; will rescan");
    g_connected = false;
    g_testDone = false;
    delay(1500);
    return;
  }

  drainNotify();

  static uint32_t lastStatus = 0;
  if (millis() - lastStatus > 5000) {
    lastStatus = millis();
    Serial.printf("STATUS: connected=%d notify_total=%lu test_done=%d uptime=%lums\n",
                  client.isConnected() ? 1 : 0, (unsigned long)g_notifyCount,
                  g_testDone ? 1 : 0, (unsigned long)millis());
  }
  delay(20);
}
