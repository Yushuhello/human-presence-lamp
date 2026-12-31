# 对话与实测日志

> 最后更新：2026-12-31 22:20
> 说明：本目录保存对话记录与 2026-12-31 实测日志；日志正文未做改动，仅在此索引说明。

## 对话记录

- `2026-12-26_对话记录.jsonl`：2026-12-26 22:41 起的 Pi 会话原始记录（JSONL，可用文本编辑器/JSON 工具查看），当前快照更新至 2026-12-27 07:17。
- `2026-12-26_对话总结.md`：2026-12-26 全部对话的总结文档。

## 2026-12-31 模块实测日志（JDY-29，COM6，9600 8N1 + CRLF）

- `jdy_probe_v3_20261227.txt`：JDY 探针 v3 早期实测（当时 ESP32-S3 走原生 USB 串口；所有命令/行尾/校验位/波特率均 0 字节回复）。
- `jdy_probe_v3_20261231.txt`：改用 CH343 USB-UART 口 COM6、UART0 输出构建重测；RX 电平正常，但所有命令/行尾/校验位/波特率仍 0 字节回复——当时模块载板仅接 3.3V（低于 3.6–6V 要求，不启动），为供电问题。
- `jdy_probe_v3_20261231_2157.txt`：**载板 VCC 改接 5V 后的实测日志**：`AT+VERSION`→`+VER=JDY-29-V1.3,OTA=0169`；`AT+BAUD`→`+BAUD=4`（9600）；`AT+NAME`→`+NAME=JDY-29`；`AT+LADDR`→`+LADDR=29010100032F`；`AT+PIN`→`+PIN=123456`；`AT+ENLOG`→`+ENLOG=1`；`AT+STAT`→`+STAT=0`（未连接）；裸 `AT`、小写 `at`、仅 CR、仅 LF、无行尾、`AT+BLEEN1`/`AT+BLEEN1?` 均无回复；仅 9600 有效（9600 下 8E1/8O1 也回）。
- `ble_scan_20261231.txt`：**ESP32-S3 BLE 扫描日志（COM6，约 12 s）**：扫到 `JDY-29`，ADDR `29:01:01:00:03:2f`，RSSI -59 dBm；广播 `02 01 06 03 02 E0 FF 0B FF 90 01 88 A0 29 01 01 00 03 2F 07 09 4A 44 59 2D 32 39` = Flags 0x06 + Service UUID FFE0 + Manufacturer Data（company 0x0190，数据 `88 A0 29 01 01 00 03 2F`）+ Complete Local Name `JDY-29`；无自定义应用数据（无 State/距离/能量）→ 必须 GATT 连接透传。日志同时包含周围其他 BLE 设备。

> 备注：`docs/manuals/JDY-31-V1.3_SPP_Manual_*.pdf` 是经典 JDY-31 SPP 模块手册，仅存档参考，不适用于手上这块实测为 JDY-29 的 BLE 模块。
