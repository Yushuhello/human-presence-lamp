/*
 * ble_scan.ino — ESP32-S3 BLE 广播探测程序（用于 JDY-29 实测）
 *
 * 作用：主动扫描附近 BLE 广播，把每个设备的：
 *   地址 / 名称 / RSSI / 广播类型 / 原始广播载荷 / 厂商自定义数据 / 服务 UUID / 服务数据
 * 打到串口（115200）。同一地址+载荷只打印一次，避免刷屏。
 *
 * 目标（2026-12-31 实测已确认）：
 *   扫描到 JDY-29 — ADDR 29:01:01:00:03:2f、NAME JDY-29、RSSI -59 dBm；
 *   ADV 含 Flags 0x06 + Service UUID FFE0 + MFG 0x0190（88 A0 29 01 01 00 03 2F）
 *   + Local Name JDY-29，无自定义应用数据 ⇒ 不能无连接广播传感器数据。
 *   下一步：BLE GATT 连接透传（ESP32-S3 作 Central/GATT Client，JDY-29 作
 *   GATT Server/Peripheral；参考服务 FFE0 / 特征 FFE1，Notify 收 + Write 发，
 *   UUID/属性待枚举实测确认）。
 *
 * 硬件：ESP32-S3 核心板 HW-678A/HW-678B；串口/烧录用 COM6（CH343 USB-UART，
 *   UART0 输出构建：USBMode=default, CDCOnBoot=default, UploadMode=default，115200）；
 *   COM3 仅原生 USB 构建时使用，已不是当前串口。
 *   无线模块为 JDY-31B 6-pin 载板（实物固件实测自报 JDY-29-V1.3，BLE 5.2 纯 BLE，无 SPP）；
 *   载板 VCC 必须 5V（3.6-6V，3.3V 不启动），IO 3.3V；接线 GPIO17→JDY RXD、
 *   GPIO18←JDY TXD、GND 共地。
 */

#include <Arduino.h>
#include <BLE.h>
#include <map>

static constexpr uint32_t SCAN_MS = 6000;

static std::map<String, String> seen;  // addr -> payload hex|name (已打印过的最近广播)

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

static void onDeviceFound(const BLEAdvertisedDevice &dev) {
  String addr = dev.getAddress().toString();
  size_t plen = dev.getPayloadLength();
  const uint8_t *payload = dev.getPayload();
  String phex = payload ? toHex(payload, plen) : String();

  // 名称通常来自 scan response：去重键必须同时包含载荷和名称，
  // 否则先到的「无名称 ADV」会把后到的「带名称 scan response」吞掉。
  String key = phex + "|" + (dev.haveName() ? dev.getName() : String());
  auto it = seen.find(addr);
  if (it != seen.end() && it->second == key) {
    return;  // 同地址、同载荷、同名称才不重复打印
  }
  seen[addr] = key;

  Serial.println("----------------------------------------");
  Serial.printf("ADDR : %s\n", addr.c_str());
  Serial.printf("NAME : %s\n", dev.haveName() ? dev.getName().c_str() : "(无)");
  Serial.printf("RSSI : %d dBm\n", (int)dev.getRSSI());
  Serial.printf("TYPE : advType=%d\n", (int)dev.getAdvType());
  Serial.printf("ADV  : %u bytes | %s\n", (unsigned)plen, phex.c_str());

  if (dev.haveManufacturerData()) {
    size_t mlen = 0;
    const uint8_t *mdata = dev.getManufacturerData(&mlen);
    Serial.printf("MFG  : company=0x%04X | %u bytes | %s\n",
                  (unsigned)dev.getManufacturerCompanyId(),
                  (unsigned)mlen,
                  mdata ? toHex(mdata, mlen).c_str() : "");
  } else {
    Serial.println("MFG  : (无)");
  }

  if (dev.haveServiceUUID()) {
    for (size_t i = 0; i < dev.getServiceUUIDCount(); i++) {
      Serial.printf("UUID : %s\n", dev.getServiceUUID(i).toString().c_str());
    }
  } else {
    Serial.println("UUID : (无)");
  }

  if (dev.haveServiceData()) {
    for (size_t i = 0; i < dev.getServiceDataCount(); i++) {
      size_t slen = 0;
      const uint8_t *sdata = dev.getServiceData(i, &slen);
      Serial.printf("SDATA: %s | %u bytes | %s\n",
                    dev.getServiceDataUUID(i).toString().c_str(),
                    (unsigned)slen,
                    sdata ? toHex(sdata, slen).c_str() : "");
    }
  }
  // BLE 回调运行在协议栈任务，禁止阻塞：不要在这里调用 Serial.flush()
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println();
  Serial.println("========================================");
  Serial.println("ESP32-S3 BLE 广播探测 (JDY-29 / JDY-31B 载板)");
  Serial.println("========================================");

  BTStatus st = BLE.begin("LampScanner");
  if (!st) {
    Serial.printf("BLE.begin 失败: %s\n", st.toString());
    while (true) delay(1000);
  }
  Serial.println("BLE 初始化成功，开始扫描...");

  BLEScan scan = BLE.getScan();
  scan.setActiveScan(true);       // 发 SCAN_REQ，获取 scan response 里的名称/数据
  scan.setInterval(100);          // ms
  scan.setWindow(80);             // ms
  scan.setFilterDuplicates(true); // 同地址同载荷不重复上报
  scan.onResult(onDeviceFound);
}

void loop() {
  Serial.println();
  Serial.println(">>> 扫描 6 秒（请确认 JDY-29 载板已上电：VCC 必须 5V，AT+STAT 显示未连接也能广播）...");
  BLEScan scan = BLE.getScan();
  BLEScan::Results results = scan.startBlocking(SCAN_MS);
  Serial.printf(">>> 本轮发现 %u 个设备\n", (unsigned)results.size());
  scan.clearResults();
  Serial.println(">>> 等待 2 秒后重扫（可按 ESP32-S3 的 RST 键重新开始）");
  delay(2000);
}
