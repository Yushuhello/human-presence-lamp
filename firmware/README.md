# firmware 目录说明

当前 M2 模块单测已完成 100%；**M3 发射端固件已完整构建并通过 ST-Link 烧录成功（待接 LD2410C/JDY-29 联调）；M4 接收端固件编译通过、待烧录 COM6 真机验证**。接收端为 **ESP32-S3 核心板 HW-678A/HW-678B**（BLE Central/GATT Client + 直驱 LED）；无线模块实测为 **JDY-29（BLE 5.2 纯 BLE 透传，固件 JDY-29-V1.3, OTA=0169）**，卖家标称的 JDY-31B 双模与实物不符。

## 已有代码

| 路径 | 说明 | 状态 |
|---|---|---|
| `tx_stm32/` | **M3 发射端固件（STM32F103C8T6）**：`ld2410_parse.c/h` 雷达 0x02 帧解析、`radar_config.c/h` 雷达参数配置、`frame_encode.c/h` 11B 帧+CRC8、`tx_schedule.c/h` 19:00–22:00 窗口/24h 测试开关/10 Hz/状态变化补发/State=0 心跳/8 s 超时、`main.c` HAL 骨架；引脚 USART2 PA3←雷达TX/PA2→雷达RX、USART1 PA9→JDY RXD/PA10←JDY TXD、PC13 LED、PA4 门控（宏开关） | ✅ 已真机联调通过：MSVC 主机测试 `404 checks, 0 failures`；arm-none-eabi 构建/STM32CubeF1 HAL 构建通过并经 ST-Link 烧录；COM6 实收 10 Hz 合法 11B 帧；**LD2410C 自动配置（门 8/0.75–6 m、无人延时 1 s、静置底噪标定灵敏度）**已集成 |
| `rx_esp32s3/rx_receiver/` | **M4 正式接收端固件**：`rx_receiver.ino` + `rx_protocol.h` + README；BLE Central 连 JDY-29（按地址/名称，服务 FFE0/特征 FFE1 Notify）；A5 5A 11B 帧同步/CRC8/Type/State 校验；**板载 WS2812 RGB（GPIO48，内置；外接 LED 已取消）**（State≠0 亮+保持 1 s；2 s 无合法帧失联 2 Hz 闪）；断线重连 | ✅ 已烧录 COM6 实机通过：`arduino-cli compile` err 0/warnings 0（Flash 633908 B 48%，RAM 28832 B 8%）；banner 确认 `HOLD=1000ms`；日志 `docs/logs/rx_receiver_onboard_1000ms_20270101.txt` |
| `rx_esp32s3/ble_scan/ble_scan.ino` | BLE 主动扫描：打印地址/名称/RSSI/广播类型/原始载荷/厂商数据/服务 UUID/服务数据 | ✅ 已烧录验证（COM6，约 12 s）：扫到 `JDY-29`（ADDR `29:01:01:00:03:2f`，RSSI -59 dBm），广播含 Flags 0x06 + Service UUID FFE0 + MFG 0x0190 数据 `88 A0 29 01 01 00 03 2F` + Local Name `JDY-29`，**无自定义应用数据**；日志 `docs/logs/ble_scan_20261231.txt` |
| `rx_esp32s3/ble_gatt_test/ble_gatt_test.ino` | BLE Central / GATT 测试：AT ping（UART1 9600）→ 扫描并连接 `JDY-29` → 枚举服务/特征 → 订阅 FFE1 Notify → 验证 UART1(GPIO17/18) ↔ BLE Notify/Write 透传 11 字节帧 | ✅ 已烧录验证（COM6）：连接 `29:01:01:00:03:2f`（RSSI -39 dBm），枚举 4 服务：`1800` GAP、**`FFE0`（FFE1 handle 0x000C + FFE2 handle 0x000F，均 read=0 write=1 writeNR=1 notify=1）**、`f000ffc0-...`（疑似 OTA）、`f0290001-...`；UART1→Notify 4 条逐字节一致（3×11B + 22B ASCII），GATT Write FFE1（withResponse=1）→OK→UART1 收到一致 11B，notify_total=5；日志 `docs/logs/ble_gatt_test_20261231.txt` |
| `rx_esp32s3/ld2410_test/ld2410_test.ino` | LD2410C 读帧单测（M2）：ESP32-S3 UART1 256000 8N1（RX=GPIO18←雷达 UART_TX，TX=GPIO17→雷达 UART_RX，VCC=5V，GND 共地，OUT 悬空；先拔掉 JDY 信号线）；解析 `F4 F3 F2 F1 | len(2B LE) | data | F8 F7 F6 F5` 与 0x02 普通模式帧 | ✅ 已烧录验证（COM6）：10 Hz 连续上传；9 s `rxBytes=2691 frames=117 valid=117 badTail=0`；12 s 抓包 122 帧有效（BOTH 103 / STATIC 19，距离 30–82 cm，能量常 100）；示例 `state=3(BOTH) motion=59cm/100 static=46cm/100 detect=42cm`；日志 `docs/logs/ld2410_test_20261231.txt` |
| `rx_esp32s3/ld2410_calibrate/ld2410_calibrate.ino` | LD2410C **底噪标定工具**（临时直连雷达 UART）：查询固件版本（`0x00A0`）→ 优先尝试模块自动底噪检测（`0x000B`/`0x001B`）→ 不支持则自动回退工程模式手动标定（`0x0062` 工程帧采集 30 s、每门 max/p95/mean、阈值=max+8 clamp 5..95、`0x0064` 写入、`0x0063` 关闭、`0x0061` 读回）→ 打印可同步回 `tx_stm32/radar_config.c` 的灵敏度数组 → `[MONITOR]` 监测普通帧。接线：雷达 TX→GPIO18、雷达 RX→GPIO17、VCC=5V、GND 共地，拔掉 STM32/JDY 信号线；说明 `docs/06-雷达底噪标定说明.md` | ✅ 已实测完成静置底噪标定（2027-01-01 19:54，雷达临时直连 ESP32 COM6）：V2.68 自动底噪 `0x000B` ACK OK 但 `0x001B` 状态=0（未完成），自动回退工程模式 30 s：engFrames=301、state!=0=0（0.0%）；写入 9 门阈值并读回：运动 `{29,21,18,17,13,14,12,13,16}`、静止 `{8,8,18,16,13,11,14,12,11}`；已同步 `tx_stm32/radar_config.c` 并重烧 STM32；ESP32 已烧回 `rx_receiver`；日志 `docs/logs/ld2410_calibrate_20270101.txt` |
| `rx_esp32s3/jdy_bridge/jdy_bridge.ino` | COM6（CH343 USB-UART，UART0 输出）115200 ↔ UART1 9600 8N1 透明桥（GPIO17→JDY RXD，GPIO18←JDY TXD），用于无 USB-TTL 时配置 JDY-29 | ✅ 已烧录，开机横幅验证 |
| `rx_esp32s3/radar_bridge/radar_bridge.ino` | LD2410C 原始串口桥（RadarScope 上位机用）：UART1 256000 8N1（GPIO18←雷达 TX、GPIO17→雷达 RX，VCC=5V，GND 共地，OUT 悬空）↔ UART0/CH343（COM6）256000 8N1 双向透传；不打印 banner/日志，保持二进制帧流干净 | ✅ 已编译并烧录 COM6 验证（Flash 279845 B / RAM 23008 B，剩余 304672 B）；真机采样 26 帧/10.4 Hz、`bad_tail=0 junk_bytes=0`；录制 CSV→回放正常；联调日志 `docs/logs/radar_host_serial_20260101.txt`，说明 `docs/05-雷达上位机使用说明.md` |
| `rx_esp32s3/jdy_probe/jdy_probe.ino` | UART 探针 v3：多种命令/行尾（CRLF、CR、LF、无行尾）、8N1/8E1/8O1 校验位、波特率扫描；之后转入 9600 桥模式 | ✅ 已实测（COM6，9600 8N1 + CRLF）：`AT+VERSION`→`+VER=JDY-29-V1.3,OTA=0169`、`AT+BAUD`→`+BAUD=4`、`AT+NAME`→`+NAME=JDY-29`、`AT+LADDR`→`+LADDR=29010100032F`、`AT+PIN`→`+PIN=123456`、`AT+ENLOG`→`+ENLOG=1`、`AT+STAT`→`+STAT=0`；裸 `AT`/小写 `at`/仅 CR/LF/无行尾/`AT+BLEEN1` 无回复；日志 `docs/logs/jdy_probe_v3_20261231_2157.txt`（此前 3.3V 供电时的 0 字节日志：`jdy_probe_v3_20261227.txt`、`jdy_probe_v3_20261231.txt`） |
| `rx_esp32s3/uart_diag/uart_diag.ino` | UART1 内部回环自检（验证 ESP32-S3 USB↔UART1 通路） | ✅ 已烧录验证，内部回环通过 |

> 说明：调试程序源码/输出注释本轮仅更新硬件说明与横幅文字（未改探针命令表与运行逻辑）；注释中仍保留“JDY-31B 6-pin carrier”的硬件称谓，实物固件以实测 **JDY-29-V1.3** 为准。`ble_scan.ino` 扫描会同时列出周围其他 BLE 设备，`docs/logs/ble_scan_20261231.txt` 中已包含 JDY-29 条目。
>
> 编译/上传（COM6，UART0 输出）建议设置环境变量 `TEMP`/`TMP` 到 `C:\Users\123\.cache\arduino_tmp`、并用 `--build-path C:/Users/123/.cache/arduino_build/gatt` 避开系统 Temp 目录权限错误。已知现象：JDY-29 长时间空闲后曾出现 AT 不回复且不广播，断电重上电（VCC=5V）后恢复；GATT 测试首次重跑前先给 JDY-29 重新上电。

### ESP32-S3 工具链与烧录参数

- core：Arduino-ESP32 **4.0.0**；`arduino-cli`：`C:/Users/123/.local/bin/arduino-cli.exe`，配置 `D:/Apps/Arduino15/arduino-cli.yaml`。
- 板型：**ESP32-S3 核心板 HW-678A/HW-678B**（ESP32-S3-WROOM-1；HW-678A 16M Flash/8M PSRAM，HW-678B 8M/2M；36 IO；板载 WS2812 RGB=GPIO48；双 Type-C：丝印 **COM**=CH343 USB-UART→**COM6**，USB-OTG=原生 USB）。外接 LED：GPIO4 → 220Ω → LED → GND，高电平点亮。`5Vin` 需 IN-OUT 短接或焊 0Ω 才输出 5V。
- **当前烧录/串口口：COM6**（CH343，VID:PID `1A86:55D3`，115200）；原生 USB 口（旧 COM3 方案）已作废。
- **FQBN（UART0 输出，当前方案）**：`esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,UploadMode=default`，烧录 `-p COM6`。
- **Arduino IDE 等价设置**：**USB Mode = USB-OTG (TinyUSB)**、**USB CDC On Boot = Disabled**、**Upload Mode = UART0 / Hardware CDC**；此时 Arduino `Serial`（115200）走 UART0，经 CH343 在 COM6 显示日志。不要用 `USBMode=hwcdc`（那样 Serial 走原生 USB，COM6 看不到应用日志）。
- 接线（串口测试/桥）：ESP32-S3 **GPIO17(UART1 TX)→JDY-29 RXD**，**GPIO18(UART1 RX)←JDY-29 TXD**，**JDY-29 载板 VCC→5V**（**必须 3.6–6V，只给 3.3V 不启动**；IO 仍 3.3V 电平），**GND→GND 共地**，EN 保持当前接法（悬空或 3V3，未做对比验证），STATE 悬空。雷达接线（发射端）：STM32 USART2 PA3←雷达 TX、PA2→雷达 RX，雷达 UART 256000 8N1，VCC 5V（建议 5V、>200mA）。

## 当前状态与下一步（硬件上板验证）

- ✅ **ESP32-S3 雷达原始串口桥 `radar_bridge.ino` 已编译并烧录验证**（COM6，UART1 256000 ↔ COM6 256000，纯二进制透传）：供 `host/radar_scope` RadarScope 上位机直连；先拔掉 JDY 信号线，测完后可烧回 `ble_gatt_test.ino` 或 `jdy_bridge.ino`。
- ✅ **ESP32-S3 BLE Central GATT 测试通过**：`ble_gatt_test.ino`（COM6）连接 `JDY-29`（ADDR `29:01:01:00:03:2f`，RSSI -39 dBm），枚举 4 个服务（`1800` GAP、`FFE0`：FFE1 handle 0x000C + FFE2 handle 0x000F 均 read=0/write=1/writeNR=1/notify=1、`f000ffc0-...` 疑似 OTA、`f0290001-...`）；订阅 FFE1 Notify 后 UART1(GPIO17) 发 4 条数据（3×11B + 22B ASCII）→ Notify 逐字节一致；GATT Write FFE1（withResponse=1）11B → OK → UART1(GPIO18) 收到完全一致 11B；notify_total=5，连接稳定；日志 `docs/logs/ble_gatt_test_20261231.txt`。
- ✅ **LD2410C 读帧单测通过**：`ld2410_test.ino`（COM6，ESP32-S3 UART1 256000 8N1，GPIO18←雷达 TX、GPIO17→雷达 RX，VCC=5V），10 Hz 连续上报 23B 帧；9 s `frames=117 valid=117 badTail=0`，12 s 抓包 122 帧有效（BOTH 103 / STATIC 19）；修正 `docs/04` 帧字段偏移（探测距离 9–10、0x55 偏移 11、0x00 偏移 12）；日志 `docs/logs/ld2410_test_20261231.txt`。
- ✅ **M3 发射端固件已构建并烧录（ST-Link SWD，2027-01-01 09:53）**：`tx_stm32/`（见上，`build.sh` / `linker/` / `flash_stlink.sh`）；`st-flash` 写入并校验通过（ST-Link V2，chip_id 0x410）；下一步接 LD2410C/JDY-29 联调并确认 PC13 点灯。
- ✅ **M4 接收端固件已烧录 COM6 验证（最终方案：板载 WS2812 GPIO48，保持 1 s）**：`rx_esp32s3/rx_receiver/`（见上）；已替换原 `radar_bridge`，RadarScope 真机测试需重新烧回；日志 `docs/logs/rx_receiver_onboard_1000ms_20270101.txt`。
- ⬜ 之后进入 M5 联调（距离/延迟/误触发/功耗）与 M6 验收归档；Q-02/Q-03 仍待确认。

## 当前固件目录

```
firmware/
├── tx_stm32/                  # M3 发射端：STM32F103C8T6 + LD2410C + JDY-29
│   ├── ld2410_parse.c/h       # 雷达帧解析（F4F3F2F1...F8F7F6F5，仅类型 0x02）
│   ├── frame_encode.c/h       # 11 字节无线帧 + CRC8（与 tools/protocol.py 一致）
│   ├── tx_schedule.c/h        # 每日 3h 窗口 / 10Hz / 状态变化补发 / 心跳 / 超时
│   ├── main.c                 # STM32Cube HAL 风格骨架
│   └── host_tests/            # MSVC/gcc 主机测试、arm 交叉编译检查脚本
└── rx_esp32s3/                # 接收端 ESP32-S3
    ├── rx_receiver/           # M4 正式接收端固件（BLE Central + 11B 解析 + LED）
    ├── ble_scan/ ble_gatt_test/ ld2410_test/ jdy_bridge/ jdy_probe/ uart_diag/ radar_bridge/  # 已验证调试/测试程序
```

协议与参数以 [`../docs/04-通信协议设计.md`](../docs/04-通信协议设计.md) 为准；接线以 [`../docs/03-接线说明.md`](../docs/03-接线说明.md) 为准；PC 端对照自测：

```bash
python ../tools/protocol.py   # 应输出 all self-tests passed
```

STM32 工具链：arm-none-eabi-gcc 14.2.1 + STM32CubeF1 HAL/CMSIS（构建脚本 `firmware/tx_stm32/build.sh`），烧录 ST-Link SWD（stlink v1.9.0 `st-flash`，见 `firmware/tx_stm32/README.md`）；ESP32-S3 使用 Arduino-ESP32 core 4.0.0（`arduino-cli` 或 Arduino IDE）。
