/*
 * rx_receiver.ino — M4 正式接收端固件（ESP32-S3 BLE Central + Peripheral）
 *
 * 功能：
 *   0. 同时作为 BLE Peripheral（设备名 HumanLamp-RX，Nordic UART Service）：
 *      PC 可写 RX 特征发送 ASCII 行命令（PING -> 通知 PONG，STATUS -> 通知当前 STATUS 行），
 *      TX 特征 Notify 转发每个有效雷达 FRAME 行与关键/周期 STATUS 行；
 *      与下面连接 JDY-29 的 Central 链路并存（NimBLE 多连接），互不干扰；
 *   1. BLE Central 扫描并连接 JDY-29（按地址 29:01:01:00:03:2f 或名称 JDY-29）；
 *   2. 枚举 GATT 服务 FFE0，选特征 FFE1（实测 handle 0x000C）订阅 Notify；
 *   3. Notify 回调只把字节写入环形缓冲（不进 Serial、不做耗时操作），
 *      主循环把字节喂给 rx_protocol.h 的 A5 5A 滑动窗口解析器：
 *      11 字节定长帧，CRC8（poly 0x07, init 0x00, bytes 2..9），Type=0x01，State<=3；
 *   4. 解析 State/Distance/MovingEnergy/StaticEnergy/Flags 并驱动板载 WS2812 小灯（GPIO48，最终方案）：
 *      - 合法帧 State!=0：立即点亮并刷新 HOLD=1000 ms 保持计时；
 *      - 合法帧 State==0：保持计时未到继续亮，到期熄灭；
 *      - LINK_TIMEOUT_MS=2000 ms 无合法帧：失联，LED 2 Hz 闪烁（亮 250 / 灭 250 ms），
 *        恢复合法帧即退出；
 *      - 已去除外接 LED（GPIO4）方案，不再使用 RX_ONBOARD_RGB 编译宏。
 *   5. 断线检测（BLEClient::isConnected 轮询）后自动重扫/重连；
 *   6. LED 状态机由独立 FreeRTOS 任务每 20 ms 刷新，保证扫描/连接阻塞期间也能按
 *      1 s 保持 / 2 s 失联超时 / 2 Hz 闪烁运行；串口日志全部在主循环打印。
 *
 * 硬件：ESP32-S3 核心板 HW-678A/HW-678B（COM 口 CH343→COM6，UART0 输出构建）；
 *   小灯：板载 WS2812 RGB（GPIO48，暖黄绿低亮度），不接任何外接 LED；
 *   发射端 JDY-29 由 STM32 侧 5V 供电（3.6–6V，3.3V 不启动），接收端不接 JDY 的 UART。
 *
 * 参考：docs/04-通信协议设计.md、tools/protocol.py、
 *   firmware/rx_esp32s3/ble_gatt_test/ble_gatt_test.ino（Arduino-ESP32 core 4.0.0 BLE API 实测用法）。
 */
#include <Arduino.h>
#include <BLE.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <esp32-hal-rgb-led.h>

#include "rx_protocol.h"

// ---------------- 参数 ----------------
static const uint8_t ONBOARD_RGB_PIN = 48;  // HW-678A/B 板载 WS2812 数据脚（最终方案：仅板载小灯）
static const char *TARGET_NAME = "JDY-29";
static const char *TARGET_ADDR = "29:01:01:00:03:2f";
static const uint16_t TARGET_SVC16 = 0xFFE0;
static const uint16_t TARGET_CHR16 = 0xFFE1;  // 实测 handle 0x000C，Notify/Write
static const uint32_t SCAN_MS = 6000;
static const uint32_t CONNECT_TIMEOUT_MS = 8000;
static const uint32_t RECONNECT_DELAY_MS = 1000;
static const uint32_t STATUS_INTERVAL_MS = 5000;
static const uint16_t RING_CAP = 512;  // 必须为 2 的幂

// PC 侧外设（Nordic UART Service）参数
static const char *BLE_DEVICE_NAME = "HumanLamp-RX";
static const char *NUS_SVC_UUID_STR = "6E400001-B5A3-F393-E0A9-E50E24DCCA9E";
static const char *NUS_RX_UUID_STR = "6E400002-B5A3-F393-E0A9-E50E24DCCA9E";
static const char *NUS_TX_UUID_STR = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E";
static const uint32_t ADV_RETRY_MS = 1000;
static const size_t PC_CMD_MAX = 64;

static const BLEUUID SVC_UUID(TARGET_SVC16);
static const BLEUUID CHR_UUID(TARGET_CHR16);
static const BLEUUID NUS_SVC_UUID(NUS_SVC_UUID_STR);
static const BLEUUID NUS_RX_UUID(NUS_RX_UUID_STR);
static const BLEUUID NUS_TX_UUID(NUS_TX_UUID_STR);

// ---------------- BLE / 环形缓冲 ----------------
static BLEClient g_client;
static bool g_bleReady = false;
static bool g_connected = false;

// PC 侧外设状态（NimBLE host 任务回调与主循环共享，简单标量用 volatile）
static BLEServer g_server;
static BLEService g_nusSvc;
static BLECharacteristic g_rxChr;
static BLECharacteristic g_txChr;
static BLEAdvertising g_adv;
static bool g_peripheralReady = false;
static bool g_advOk = false;
static uint32_t g_advRetryMs = 0;
static volatile bool g_pcConnected = false;
static volatile bool g_txSubscribed = false;
static volatile uint16_t g_pcMtu = 23;
static char g_cmdLine[PC_CMD_MAX];
static size_t g_cmdLen = 0;

static uint8_t g_ring[RING_CAP];
static uint16_t g_ringHead = 0;
static uint16_t g_ringTail = 0;
static uint32_t g_ringDrops = 0;
static uint32_t g_notifyEvents = 0;
static portMUX_TYPE g_ringMux = portMUX_INITIALIZER_UNLOCKED;

static RxStream g_stream;
static portMUX_TYPE g_ledMux = portMUX_INITIALIZER_UNLOCKED;
static RxLedState g_led;

// ---------------- LED 驱动（纯状态机在 rx_protocol.h） ----------------
static void ledWrite(bool on) {
  static int8_t last = -1;
  if ((int8_t)on == last) return;
  last = on ? 1 : 0;
  if (on) {
    rgbLedWrite(ONBOARD_RGB_PIN, 16, 24, 0);  // 暖黄绿，低亮度（板载 WS2812）
  } else {
    rgbLedWrite(ONBOARD_RGB_PIN, 0, 0, 0);
  }
}

static void ledRefresh(uint32_t now_ms) {
  bool on;
  portENTER_CRITICAL(&g_ledMux);
  rx_led_update(&g_led, now_ms);
  on = g_led.led_on;
  portEXIT_CRITICAL(&g_ledMux);
  ledWrite(on);
}

static void ledOnValidFrame(const RxReport &r, uint32_t now_ms) {
  bool on;
  portENTER_CRITICAL(&g_ledMux);
  rx_led_on_frame(&g_led, &r, now_ms);
  on = g_led.led_on;
  portEXIT_CRITICAL(&g_ledMux);
  ledWrite(on);
}

static void ledSnapshot(bool *on, bool *lost) {
  portENTER_CRITICAL(&g_ledMux);
  *on = g_led.led_on;
  *lost = g_led.link_lost;
  portEXIT_CRITICAL(&g_ledMux);
}

// ---------------- PC 侧外设：STATUS 行与 TX 通知 ----------------
// 生成单行 STATUS（以 \n 结尾），串口周期日志与 PC 的 STATUS 命令共用
static int formatStatusLine(char *buf, size_t cap) {
  bool ledOn = false;
  bool linkLost = false;
  ledSnapshot(&ledOn, &linkLost);
  uint32_t drops;
  uint32_t notifyCnt;
  portENTER_CRITICAL(&g_ringMux);
  drops = g_ringDrops;
  notifyCnt = g_notifyEvents;
  portEXIT_CRITICAL(&g_ringMux);
  uint32_t now = (uint32_t)millis();
  int n = snprintf(buf, cap,
                   "STATUS up=%lums connected=%d notify=%lu frames=%lu crcErr=%lu badType=%lu badState=%lu junk=%lu ringDrop=%lu led=%d linkLost=%d\n",
                   (unsigned long)now, g_connected ? 1 : 0, (unsigned long)notifyCnt,
                   (unsigned long)g_stream.valid_frames, (unsigned long)g_stream.bad_crc,
                   (unsigned long)g_stream.bad_type, (unsigned long)g_stream.bad_state,
                   (unsigned long)g_stream.junk_bytes, (unsigned long)drops,
                   ledOn ? 1 : 0, linkLost ? 1 : 0);
  if (n < 0) {
    return -1;
  }
  if ((size_t)n >= cap) {
    return (int)(cap - 1);
  }
  return n;
}

// 通过 TX 特征通知文本；NimBLE notify 不做分片，这里按对端 MTU-3 切块；无订阅者时静默丢弃
static void bleNotifyText(const char *text, size_t len) {
  if (!g_txChr || !g_pcConnected || !g_txSubscribed || !text || len == 0) {
    return;
  }
  uint16_t mtu = g_pcMtu;
  size_t chunk = (mtu > 3) ? (size_t)(mtu - 3) : 20;
  size_t off = 0;
  while (off < len) {
    size_t n = len - off;
    if (n > chunk) {
      n = chunk;
    }
    g_txChr.notify((const uint8_t *)(text + off), n);
    off += n;
  }
}

// 独立任务：BLE 扫描/连接阻塞主循环时仍按时刷新保持超时与失联 2 Hz 闪烁
static void ledTask(void *arg) {
  (void)arg;
  for (;;) {
    ledRefresh((uint32_t)millis());
    vTaskDelay(pdMS_TO_TICKS(20));
  }
}

static void waitWithLed(uint32_t wait_ms) {
  uint32_t start = (uint32_t)millis();
  while ((uint32_t)(millis() - start) < wait_ms) {
    ledRefresh((uint32_t)millis());
    delay(10);
  }
}

// ---------------- Notify -> 环形字节缓冲（回调内不打印/不阻塞） ----------------
static void ringClear() {
  portENTER_CRITICAL(&g_ringMux);
  g_ringHead = 0;
  g_ringTail = 0;
  portEXIT_CRITICAL(&g_ringMux);
}

static void onNotify(BLERemoteCharacteristic &chr, const uint8_t *data, size_t len,
                     BLESubscription kind) {
  (void)chr;
  (void)kind;
  if (!data || len == 0) {
    return;
  }
  portENTER_CRITICAL(&g_ringMux);
  for (size_t i = 0; i < len; i++) {
    uint16_t next = (uint16_t)((g_ringHead + 1u) & (RING_CAP - 1u));
    if (next == g_ringTail) {
      g_ringDrops++;  // 缓冲满：丢弃字节并计数（主循环打印 STATUS 时可见）
    } else {
      g_ring[g_ringHead] = data[i];
      g_ringHead = next;
    }
  }
  g_notifyEvents++;
  portEXIT_CRITICAL(&g_ringMux);
}

// 主循环消费环形缓冲：逐字节解析；合法帧触发 LED 并按主循环日志打印
static void drainRing() {
  for (;;) {
    uint8_t b = 0;
    bool has = false;
    portENTER_CRITICAL(&g_ringMux);
    if (g_ringHead != g_ringTail) {
      b = g_ring[g_ringTail];
      g_ringTail = (uint16_t)((g_ringTail + 1u) & (RING_CAP - 1u));
      has = true;
    }
    portEXIT_CRITICAL(&g_ringMux);
    if (!has) {
      break;
    }

    RxReport report;
    if (rx_stream_feed(&g_stream, b, &report)) {
      uint32_t now = (uint32_t)millis();
      ledOnValidFrame(report, now);
      char line[128];
      int n = snprintf(line, sizeof(line),
                       "FRAME seq=%u state=%u dist=%ucm movE=%u staE=%u flags=0x%02X\n",
                       (unsigned)report.seq, (unsigned)report.state,
                       (unsigned)report.distance_cm, (unsigned)report.moving_energy,
                       (unsigned)report.static_energy, (unsigned)report.flags);
      if (n > 0) {
        size_t len = ((size_t)n < sizeof(line)) ? (size_t)n : sizeof(line) - 1;
        Serial.write((const uint8_t *)line, len);
        bleNotifyText(line, len);
      }
    }
  }
}

// ---------------- PC 侧 BLE Peripheral（NUS GATT Server） ----------------
// RX 写回调：按行解析 ASCII 命令（\n 或 \r\n 结尾）
//   PING   -> 通知 "PONG\n"
//   STATUS -> 通知当前 STATUS 行
//   其它   -> 通知 "ERR unknown command\n"
static void pcHandleLine(const char *line) {
  if (strcmp(line, "PING") == 0) {
    static const char pong[] = "PONG\n";
    bleNotifyText(pong, sizeof(pong) - 1);
    return;
  }
  if (strcmp(line, "STATUS") == 0) {
    char buf[256];
    int n = formatStatusLine(buf, sizeof(buf));
    if (n > 0) {
      bleNotifyText(buf, (size_t)n);
    }
    return;
  }
  static const char err[] = "ERR unknown command\n";
  bleNotifyText(err, sizeof(err) - 1);
}

static void onPcRxWrite(BLECharacteristic &chr, const BLEConnInfo &conn) {
  (void)conn;
  size_t len = 0;
  const uint8_t *data = chr.getValue(&len);
  if (!data || len == 0) {
    return;
  }
  for (size_t i = 0; i < len; i++) {
    char c = (char)data[i];
    if (c == '\r') {
      continue;
    }
    if (c == '\n') {
      if (g_cmdLen > 0) {
        g_cmdLine[g_cmdLen] = '\0';
        pcHandleLine(g_cmdLine);
      }
      g_cmdLen = 0;
    } else if (g_cmdLen + 1 < sizeof(g_cmdLine)) {
      g_cmdLine[g_cmdLen++] = c;
    } else {
      g_cmdLen = 0;  // 超长行：丢弃整行，避免残留半截命令
    }
  }
}

// 创建外设服务并开始广播；失败不致命，主循环 peripheralTick 重试广播
static bool setupPeripheral() {
  if (g_peripheralReady) {
    return true;
  }
  g_server = BLE.createServer();
  if (!g_server) {
    Serial.println("PC BLE: createServer FAILED");
    return false;
  }
  g_server.onConnect([](BLEServer &server, const BLEConnInfo &conn) {
    (void)server;
    g_pcConnected = true;
    g_txSubscribed = false;
    g_advOk = false;
    g_cmdLen = 0;
    uint16_t mtu = conn.getMTU();
    g_pcMtu = (mtu >= 23) ? mtu : 23;
    Serial.printf("PC BLE: connected addr=%s handle=%u mtu=%u\n",
                  conn.getAddress().toString().c_str(), (unsigned)conn.getHandle(),
                  (unsigned)g_pcMtu);
  });
  g_server.onDisconnect([](BLEServer &server, const BLEConnInfo &conn, uint8_t reason) {
    (void)server;
    g_pcConnected = false;
    g_txSubscribed = false;
    g_advOk = false;
    g_advRetryMs = (uint32_t)millis();
    Serial.printf("PC BLE: disconnected addr=%s reason=0x%02X\n",
                  conn.getAddress().toString().c_str(), (unsigned)reason);
  });
  g_server.onMtuChanged([](BLEServer &server, const BLEConnInfo &conn, uint16_t mtu) {
    (void)server;
    (void)conn;
    if (mtu >= 23) {
      g_pcMtu = mtu;
    }
    Serial.printf("PC BLE: mtu=%u\n", (unsigned)mtu);
  });

  g_nusSvc = g_server.createService(NUS_SVC_UUID, 15);
  if (!g_nusSvc) {
    Serial.println("PC BLE: createService FAILED");
    return false;
  }
  g_rxChr = g_nusSvc.createCharacteristic(NUS_RX_UUID, BLEProperty::Write | BLEProperty::WriteNR,
                                          BLEPermission::WriteOpen);
  g_txChr = g_nusSvc.createCharacteristic(NUS_TX_UUID, BLEProperty::Notify, BLEPermission::None);
  if (!g_rxChr || !g_txChr) {
    Serial.println("PC BLE: createCharacteristic FAILED");
    return false;
  }
  g_rxChr.onWrite(onPcRxWrite);
  g_txChr.onSubscribe([](BLECharacteristic &chr, const BLEConnInfo &conn, uint16_t subValue) {
    (void)chr;
    g_txSubscribed = (subValue & 0x0001u) != 0;
    Serial.printf("PC BLE: tx notify %s handle=%u subValue=0x%04X\n",
                  g_txSubscribed ? "enabled" : "disabled", (unsigned)conn.getHandle(),
                  (unsigned)subValue);
    if (g_txSubscribed) {
      char buf[256];
      int n = formatStatusLine(buf, sizeof(buf));
      if (n > 0) {
        bleNotifyText(buf, (size_t)n);
      }
    }
  });

  BTStatus st = g_server.start();
  if (!st) {
    Serial.printf("PC BLE: server.start FAILED: %s\n", st.toString());
    return false;
  }

  g_adv = BLE.getAdvertising();
  g_adv.setName(BLE_DEVICE_NAME);
  g_adv.addServiceUUID(NUS_SVC_UUID);
  g_adv.setScanResponse(true);
  g_adv.setInterval(100, 200);
  g_advRetryMs = (uint32_t)millis() - ADV_RETRY_MS;  // 首次失败时主循环立即重试
  st = g_adv.start();
  g_advOk = (bool)st;
  if (!st) {
    Serial.printf("PC BLE: advertising start FAILED: %s (will retry)\n", st.toString());
  } else {
    Serial.printf("PC BLE: advertising name=%s service=%s\n", BLE_DEVICE_NAME, NUS_SVC_UUID_STR);
  }
  g_peripheralReady = true;
  return true;
}

// 主循环调度：PC 未连接且当前未广播时重试（连接后广播自动停止，断开后重新开始）
static void peripheralTick(uint32_t now) {
  if (!g_peripheralReady || g_pcConnected || g_advOk) {
    return;
  }
  if ((uint32_t)(now - g_advRetryMs) < ADV_RETRY_MS) {
    return;
  }
  g_advRetryMs = now;
  BTStatus st = g_adv.start();
  g_advOk = (bool)st;
  if (!st) {
    Serial.printf("PC BLE: advertising retry FAILED: %s\n", st.toString());
  } else {
    Serial.printf("PC BLE: advertising started name=%s\n", BLE_DEVICE_NAME);
  }
}

// ---------------- BLE 扫描 / 连接 / 订阅 ----------------
static bool connectToTarget(const BLEAdvertisedDevice &dev) {
  Serial.printf("CONNECT: addr=%s name=%s rssi=%d\n", dev.getAddress().toString().c_str(),
                dev.haveName() ? dev.getName().c_str() : "(none)", (int)dev.getRSSI());

  g_client = BLE.createClient();
  if (!g_client) {
    Serial.println("CONNECT: createClient FAILED");
    return false;
  }

  BTStatus st = g_client.connect(dev, CONNECT_TIMEOUT_MS);
  if (!st) {
    Serial.printf("CONNECT: connect FAILED: %s\n", st.toString());
    return false;
  }

  st = g_client.discoverServices();
  if (!st) {
    Serial.printf("CONNECT: discoverServices FAILED: %s\n", st.toString());
    g_client.disconnect();
    return false;
  }

  auto services = g_client.getServices();
  BLERemoteCharacteristic dataChr;
  bool haveChr = false;
  uint16_t chrHandle = 0;
  for (auto &svc : services) {
    if (svc.getUUID() == SVC_UUID) {
      auto chars = svc.getCharacteristics();
      for (auto &ch : chars) {
        if (ch.getUUID() == CHR_UUID) {
          dataChr = ch;
          haveChr = true;
          chrHandle = ch.getHandle();
          break;
        }
      }
      if (haveChr) {
        break;
      }
    }
  }
  if (!haveChr) {
    Serial.println("CONNECT: service FFE0 / char FFE1 not found");
    g_client.disconnect();
    return false;
  }
  if (!dataChr.canNotify()) {
    Serial.println("CONNECT: FFE1 cannot Notify");
    g_client.disconnect();
    return false;
  }

  BTStatus sub = dataChr.subscribe(BLESubscription::Notify, onNotify);
  if (!sub) {
    Serial.printf("CONNECT: subscribe Notify FAILED: %s\n", sub.toString());
    g_client.disconnect();
    return false;
  }
  delay(600);  // 等 CCCD 生效（与 ble_gatt_test 实测一致）
  Serial.printf("CONNECT: OK service=FFE0 char=FFE1 handle=0x%04X notify=subscribed\n",
                (unsigned)chrHandle);
  return true;
}

static bool scanAndConnect() {
  BLEScan scan = BLE.getScan();
  scan.setActiveScan(true);
  scan.setInterval(100);
  scan.setWindow(80);
  scan.setFilterDuplicates(false);
  BLEScan::Results results = scan.startBlocking(SCAN_MS);
  size_t count = results.size();

  BLEAdvertisedDevice target;
  bool found = false;
  for (const BLEAdvertisedDevice &dev : results) {
    String addr = dev.getAddress().toString();
    bool addrHit = addr.equalsIgnoreCase(TARGET_ADDR);
    bool nameHit = dev.haveName() && dev.getName() == TARGET_NAME;
    if (!found && (addrHit || nameHit)) {
      target = dev;
      found = true;
      Serial.printf("SCAN: match by %s addr=%s name=%s rssi=%d\n", addrHit ? "addr" : "name",
                    addr.c_str(), dev.haveName() ? dev.getName().c_str() : "(none)",
                    (int)dev.getRSSI());
    }
  }
  Serial.printf("SCAN: done devices=%u found=%d\n", (unsigned)count, found ? 1 : 0);
  scan.clearResults();
  if (!found) {
    return false;
  }
  return connectToTarget(target);
}

// ---------------- Arduino setup / loop ----------------
void setup() {
  Serial.begin(115200);
  delay(300);
  pinMode(ONBOARD_RGB_PIN, OUTPUT);
  digitalWrite(ONBOARD_RGB_PIN, LOW);
  // 开机自检：板载 WS2812 亮 200 ms 后灭，确认灯本身可用
  rgbLedWrite(ONBOARD_RGB_PIN, 8, 16, 24);
  delay(200);
  rgbLedWrite(ONBOARD_RGB_PIN, 0, 0, 0);
  rx_stream_init(&g_stream);
  rx_led_init(&g_led);

  Serial.println();
  Serial.println("=== M4 rx_receiver: ESP32-S3 BLE Central -> JDY-29 GATT (FFE0/FFE1) ===");
  Serial.printf("LED=onboard WS2812 RGB GPIO%u; HOLD=%lums LINK_TIMEOUT=%lums BLINK=2Hz on=%lums off=%lums\n",
                (unsigned)ONBOARD_RGB_PIN, (unsigned long)RX_HOLD_MS,
                (unsigned long)RX_LINK_TIMEOUT_MS, (unsigned long)RX_BLINK_ON_MS,
                (unsigned long)(RX_BLINK_PERIOD_MS - RX_BLINK_ON_MS));
  Serial.printf("Target: addr=%s name=%s service=FFE0 char=FFE1(handle 0x000C) Notify\n",
                TARGET_ADDR, TARGET_NAME);

  if (xTaskCreate(ledTask, "rx_led", 2048, nullptr, 1, nullptr) != pdPASS) {
    Serial.println("WARN: LED task create failed; LED refreshed from main loop only");
  }

  BTStatus st = BLE.begin(BLE_DEVICE_NAME);
  if (!st) {
    Serial.printf("BLE.begin FAILED: %s (will retry)\n", st.toString());
  } else {
    g_bleReady = true;
    Serial.println("BLE init OK");
    setupPeripheral();
  }
}

void loop() {
  static uint32_t lastStatusMs = 0;

  uint32_t now = (uint32_t)millis();
  ledRefresh(now);

  if (!g_bleReady) {
    BTStatus st = BLE.begin(BLE_DEVICE_NAME);
    if (!st) {
      Serial.printf("BLE.begin retry FAILED: %s\n", st.toString());
      waitWithLed(5000);
      return;
    }
    g_bleReady = true;
    Serial.println("BLE init OK (retry)");
    setupPeripheral();
  }
  peripheralTick(now);

  // 周期 STATUS：串口在 JDY 已连接时打印，PC 已订阅 TX 时同时通知
  if ((uint32_t)(now - lastStatusMs) >= STATUS_INTERVAL_MS) {
    lastStatusMs = now;
    char line[256];
    int n = formatStatusLine(line, sizeof(line));
    if (n > 0) {
      if (g_connected) {
        Serial.write((const uint8_t *)line, (size_t)n);
      }
      bleNotifyText(line, (size_t)n);
    }
  }

  if (!g_connected) {
    ringClear();
    rx_stream_reset_buffer(&g_stream);
    Serial.printf("SCAN: searching %s / %s ...\n", TARGET_ADDR, TARGET_NAME);
    if (scanAndConnect()) {
      ringClear();
      rx_stream_reset_buffer(&g_stream);
      g_connected = true;
      lastStatusMs = (uint32_t)millis();
      Serial.println("EVENT: connected; waiting Notify frames");
    } else {
      Serial.println("RECONNECT: attempt failed; retrying");
      waitWithLed(RECONNECT_DELAY_MS);
    }
    return;
  }

  // 先消费已入队字节（断线前最后到达的帧也能计入/点亮），再检查链路
  drainRing();

  if (!g_client || !g_client.isConnected()) {
    Serial.println("EVENT: BLE disconnected; auto reconnect");
    g_connected = false;
    ringClear();
    rx_stream_reset_buffer(&g_stream);
    waitWithLed(RECONNECT_DELAY_MS);
    return;
  }

  ledRefresh((uint32_t)millis());

  delay(5);
}
