# 对话与实测日志

> 最后更新：2027-01-01 00:22
> 说明：本目录保存对话记录与 2026-12-31 实测日志；日志正文未做改动，仅在此索引说明。

## 对话记录

- `2026-12-26_对话记录.jsonl`：2026-12-26 22:41 起的 Pi 会话原始记录（JSONL，可用文本编辑器/JSON 工具查看），当前快照更新至 2026-12-27 07:17。
- `2026-12-26_对话总结.md`：2026-12-26 全部对话的总结文档。

## 2026-12-31 模块实测日志（JDY-29，COM6，9600 8N1 + CRLF）

- `jdy_probe_v3_20261227.txt`：JDY 探针 v3 早期实测（当时 ESP32-S3 走原生 USB 串口；所有命令/行尾/校验位/波特率均 0 字节回复）。
- `jdy_probe_v3_20261231.txt`：改用 CH343 USB-UART 口 COM6、UART0 输出构建重测；RX 电平正常，但所有命令/行尾/校验位/波特率仍 0 字节回复——当时模块载板仅接 3.3V（低于 3.6–6V 要求，不启动），为供电问题。
- `jdy_probe_v3_20261231_2157.txt`：**载板 VCC 改接 5V 后的实测日志**：`AT+VERSION`→`+VER=JDY-29-V1.3,OTA=0169`；`AT+BAUD`→`+BAUD=4`（9600）；`AT+NAME`→`+NAME=JDY-29`；`AT+LADDR`→`+LADDR=29010100032F`；`AT+PIN`→`+PIN=123456`；`AT+ENLOG`→`+ENLOG=1`；`AT+STAT`→`+STAT=0`（未连接）；裸 `AT`、小写 `at`、仅 CR、仅 LF、无行尾、`AT+BLEEN1`/`AT+BLEEN1?` 均无回复；仅 9600 有效（9600 下 8E1/8O1 也回）。
- `ble_scan_20261231.txt`：**ESP32-S3 BLE 扫描日志（COM6，约 12 s）**：扫到 `JDY-29`，ADDR `29:01:01:00:03:2f`，RSSI -59 dBm；广播 `02 01 06 03 02 E0 FF 0B FF 90 01 88 A0 29 01 01 00 03 2F 07 09 4A 44 59 2D 32 39` = Flags 0x06 + Service UUID FFE0 + Manufacturer Data（company 0x0190，数据 `88 A0 29 01 01 00 03 2F`）+ Complete Local Name `JDY-29`；无自定义应用数据（无 State/距离/能量）→ 必须 GATT 连接透传。日志同时包含周围其他 BLE 设备。
- `ble_gatt_test_20261231.txt`：**ESP32-S3 BLE Central / GATT 测试日志（COM6，2026-12-31 22:58，3993 字节）**：开机 UART1 AT ping 得到 27B `+VER=JDY-29-V1.3,OTA=0169\r\n`；扫描到 `JDY-29`（RSSI -39 dBm，ADV 27B）；连接成功后枚举 4 个服务：①`1800` GAP（2A00/2A01/2A02/2A04 只读）；②**`ffe0`（handle 0x000A）：`FFE1` handle 0x000C、`FFE2` handle 0x000F，均 read=0 write=1 writeNR=1 notify=1 indicate=0**；③`f000ffc0-0451-4000-b000-000000000000`（f000ffc1 0x0013 / f000ffc2 0x0016，均 write=1/writeNR=1/notify=1，疑似 OTA）；④`f0290001-4a44-5929-8000-4a4459464143`（char `ffe2` handle 0x001A read=1/write=1/notify=1）。选 `FFE0/FFE1`，`subscribe Notify: OK`。Phase1 UART1(GPIO17)→JDY RXD→BLE Notify 4 条逐字节一致：`A5 5A 01 01 03 B9 00 40 3B 01 E2`、`A5 5A 01 02 00 00 00 00 00 01 AD`、`A5 5A 01 03 02 78 00 00 2A 01 8B`（各 11B）+ ASCII `JDY29-GATT-UART-TEST\r\n`（22B）。Phase2 GATT Write FFE1（withResponse=1）`A5 5A 01 01 03 B9 00 40 3B 01 E2` → OK → UART1(GPIO18) 收到完全一致的 11B。Phase3 再发 `A5 5A 01 04 01 42 00 21 00 01 6C` → Notify 11B 一致。结尾：`GATT_TEST_DONE`、`SUMMARY: service=FFE0(char FFE1) notify_total=5 phase1=4 phase2_uart_rx=11 write=OK`；随后 uptime 18.5s–38.6s 多次 `STATUS: connected=1 notify_total=5 test_done=1`（连接稳定）。
  - 追加注意：本次重测前 JDY-29 曾处于 AT 无回复且不广播状态（此前 22:52 测试 0 字节），用户断电重新上电（VCC=5V）后恢复；疑似低功耗休眠或接线，需纳入 M4 断线重连/心跳设计。
  - 同日失败记录：`ble_gatt_test_20261231.txt` 22:52 版本（已被 22:58 成功版本覆盖）曾显示 AT ping 0 字节、扫描 8 设备无 JDY-29；不再单独保留。
- `ld2410_test_20261231.txt`：**LD2410C 读帧单测日志（ESP32-S3，COM6，UART1 256000 8N1，2026-12-31 23:40，约 12 s）**：接线 RX=GPIO18←LD2410C UART_TX、TX=GPIO17→LD2410C UART_RX、VCC=5V、GND 共地、OUT 悬空；雷达 10 Hz 连续上报 23B 帧：`F4 F3 F2 F1 0D 00 02 AA <state> <distM lo hi> <energyM> <distS lo hi> <energyS> <detect lo hi> 55 00 F8 F7 F6 F5`；STATUS 9 s `rxBytes=2691 frames=117 valid=117 badTail=0`，12 s 抓包 122 条 `RADAR` 有效解析（BOTH 103 / STATIC 19）；**日志文件实际含 #1–#123 共 123 条完整 `raw(23)` 帧**（STATUS 在 12 s 显示 122，随后追加 #123；`import_text_log` 与测试均按 123 条）；示例 `state=3(BOTH) motion=59cm/100 static=46cm/100 detect=42cm`；距离 30–82 cm、能量常为 100、探测距离 35–42 cm。首轮固件因偏移笔误把探测距离读成偏移 10–11、把 0x55 当偏移 12 导致 `valid=0`，修正为探测距离 9–10、0x55 偏移 11、0x00 偏移 12 后全部有效；`docs/04` 帧字段表同步修正。

## 2027-01-01 雷达上位机 RadarScope 联调日志

- `radar_host_serial_20260101.txt`：**RadarScope 上位机真机联调（COM6，ESP32-S3 + radar_bridge.ino + LD2410C）**：SerialSource 直连 4.0 s 收到 26 帧（10.4 Hz，`bad_tail=0 junk_bytes=0`，状态静止 146 cm/能量 100/探测 127 cm，原始帧 23B）；录制 10 帧 CSV→`load_csv` 10 行→回放 0.7 s 收到 8 帧正常；真实窗口演示模式深色界面正常刷新（11.0 Hz、48 帧、坏帧 0）；截图 `docs/images/radarscope-demo.png`、`radarscope-dark.png`、`radarscope-light.png`。

- `ble_end_to_end_20270101.txt`：**PC BLE 全链路联调日志（2027-01-01 11:22–11:23）**：供电修复为 USB 5V 后，Windows 蓝牙 bleak 扫描到 JDY-29（29:01:01:00:03:2F）与 HLK-LD2410_0603；连接 FFE0/FFE1 Notify 收到 11B 帧。首测 4 s 22 次通知（含 120 B/45 B 合并拆分，seq 0x23..0x45，state=0 dist=127 staE=7..9 flags=0x01）；复测 5 s 26 次通知共 319 B，流式重组 29 帧（seq 182..210 连续、CRC 失败 0）：state=0、distance=127 cm、movingEnergy=0、staticEnergy=4..5、flags=0x01（窗口内）。确认 LD2410C→STM32→JDY-29→BLE Notify→PC 全链路通过；ESP32-S3 断电无 COM 口，rx_receiver/LED 实机待测。

- `rx_receiver_onboard_20270101.txt`：**M4 rx_receiver 板载 WS2812 实机联调日志（2027-01-01 11:59，COM6）**：`RX_ONBOARD_RGB=1` 构建（Flash 633916 B/48%，RAM 28832 B/8%）上传成功；开机自检 200 ms；扫描 9 设备匹配 JDY-29（29:01:01:00:03:2f，RSSI -40 dBm）；连接 FFE0/FFE1 Notify 成功；雷达前有人活动，FRAME seq=139..172：state=2/3、dist 32–41 cm、movE 59–100、staE=100、flags=0x01；`STATUS up=13388ms connected=1 notify=33 frames=30 crcErr=0 badType=0 badState=0 junk=0 ringDrop=0 led=1 linkLost=0` → 板载 WS2812 点亮。烧录前关闭了占用 COM6 的 RadarScope；外接 GPIO4 LED、保持/失联闪烁/断线重连待测。

> 备注：`docs/manuals/JDY-31-V1.3_SPP_Manual_*.pdf` 是经典 JDY-31 SPP 模块手册，仅存档参考，不适用于手上这块实测为 JDY-29 的 BLE 模块。

| `rx_receiver_onboard_1000ms_20270101.txt` | `rx_receiver` 保持 1 s + 板载 WS2812 构建（COM6 115200）启动/扫描/连接日志与 27 帧（含扫描等待 9 s，约 3 Hz 含等待） | ✅ 2027-01-01 19:35 |
