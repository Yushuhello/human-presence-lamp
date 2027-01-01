# 人体感应小灯（Human Presence Lamp）

基于 **STM32F103C8T6 + 海凌科 LD2410C（24GHz 人体存在雷达）+ JDY-29 BLE 5.2 透传模块** 的“发射端 → 接收端”人体感应提示灯项目。

> **模块身份更正（2026-12-31 实测）**：卖家标称的“JDY-31B（BLE 5.2 外设 + 经典蓝牙 SPP 从机）”与实物不符；实物固件自报 **`+VER=JDY-29-V1.3,OTA=0169`**，是 **JDY-29 纯 BLE 5.2 透传模块（无经典蓝牙 SPP）**，BLE 常开。`docs/manuals/` 中归档的 `JDY-31-V1.3_SPP_Manual_*.pdf` 为经典 JDY-31 SPP 模块手册，仅存档参考，不适用于手上这块模块。

- 发射端：定时开启雷达（暂按每天连续 3 小时、19:00–22:00 规划，Q-02 待确认），读取 LD2410C 的“有人/无人、距离、能量”数据，通过 JDY-29 BLE GATT 透传发送出去。
- 接收端：ESP32-S3 作 BLE Central/GATT Client 连接 JDY-29，接收并解析数据，有人经过时点亮板载 WS2812 RGB 小灯（GPIO48；外接 LED 方案已取消）；超时无数据时自动熄灭并给出失联指示（2 Hz 闪烁）。

> 原始需求见 [`项目目标.md`](./项目目标.md)，实时进度见 [`项目进度(实时更新).md`](./项目进度(实时更新).md)。

## 系统框图

```
┌──────────────────────── 发射端 (TX) ────────────────────────┐
│                                                             │
│  LD2410C 24G 雷达 ──UART 256000──► STM32F103C8T6 ──UART──► JDY-29 BLE ──► 无线
│  (5V, 平均 79mA)     USART2         (定时/RTC/解析/组包)  USART1  9600   │
│                                                             │
└─────────────────────────────────────────────────────────────┘

                    BLE GATT 连接透传（JDY-29 = GATT Server/Peripheral）
                    ESP32-S3 = Central/GATT Client
                    服务 FFE0 / 特征 FFE1（Notify 收 + Write 发，已实测通过）
                    载荷：同一 11 字节应用层帧

┌──────────────────────── 接收端 (RX, ESP32-S3) ──────────────┐
│                                                             │
│  BLE ──► ESP32-S3 (HW-678A/HW-678B) ──GPIO48──► 板载 WS2812 RGB
│          (GATT 收帧、解析/CRC/超时/保持；COM6=CH343 串口)     │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

## 文档索引

| 文档 | 内容 |
|---|---|
| [`docs/01-项目规划.md`](./docs/01-项目规划.md) | 需求、架构、里程碑、软件流程、风险与待确认事项 |
| [`docs/02-硬件与物料清单.md`](./docs/02-硬件与物料清单.md) | 选型、BOM、工具、供电与功耗估算 |
| [`docs/03-接线说明.md`](./docs/03-接线说明.md) | 发射端 / 接收端逐引脚接线表、ASCII 接线图、AT 指令与注意事项 |
| [`docs/04-通信协议设计.md`](./docs/04-通信协议设计.md) | LD2410C 串口帧解析、无线应用层 11 字节帧、时序与 LED 逻辑 |
| [`docs/05-雷达上位机使用说明.md`](./docs/05-雷达上位机使用说明.md) | **RadarScope 雷达上位机**：安装/启动、串口桥烧录与接线、界面说明、录制回放、排障（含深/浅色截图） |
| [`host/radar_scope/`](./host/radar_scope/) | RadarScope 上位机源码、测试与说明（Python + PyQt5 + pyqtgraph；`python host/radar_scope/app.py --demo`） |
| [`docs/diagrams/系统流程图.md`](./docs/diagrams/系统流程图.md) | 最新系统架构与收发流程图（Mermaid 两张图，按 2026-12-31 实测事实绘制） |
| [`docs/diagrams/system-architecture.svg`](./docs/diagrams/system-architecture.svg) | 系统架构与收发流程图（源文件 [`system-architecture.diagram.json`](./docs/diagrams/system-architecture.diagram.json)，另附 [PNG](./docs/diagrams/system-architecture.png)；已按 2026-12-31 实测更新） |
| [`tools/protocol.py`](./tools/protocol.py) | 协议参考实现（Python，含自测）：CRC8、组包/解包、LD2410C 帧解析 |
| [`firmware/README.md`](./firmware/README.md) | ESP32-S3 工具链、烧录参数与现有调试程序说明 |
| [`docs/logs/README.md`](./docs/logs/README.md) | 实测日志索引（AT 探针、BLE 扫描、对话记录） |
| [`docs/manuals/`](./docs/manuals/) | 模块手册归档（经典 JDY-31 SPP 手册，仅参考，不适用于实测 JDY-29） |

## 当前状态

- **阶段**：M0/M1/M2 已完成；**M3 发射端已真机全链路通过**；**M4 ESP32-S3 接收端固件已烧录 COM6，板载 WS2812 实机联调通过**（2027-01-01 11:59：JDY-29 RSSI -40 dBm，连接 FFE0/FFE1 Notify，33 次通知/30 帧，crcErr=0 ringDrop=0，检测到 state=2/3、距离 32–41 cm，`led=1`；日志 `docs/logs/rx_receiver_onboard_20270101.txt`）；板载 WS2812（GPIO48）保持 1 s/失联闪烁/断线重连专项待测；**当前发射端测试期已改 24 h 工作窗口**（`TX_WINDOW_FULL_DAY=1`，定稿改回 0 恢复 19:00–22:00）；M5/M6 待开始。
  - ✅ ESP32-S3 工具链/烧录（COM6，CH343 USB-UART，UART0 输出构建 `esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,UploadMode=default`）、`jdy_bridge`、`uart_diag` 回环、`jdy_probe` v3；
  - ✅ 供电修复：JDY 载板 **VCC 必须接 5V（3.6–6V），只给 3.3V 不启动**（IO 仍 3.3V、GND 共地），改接 5V 后 AT 恢复；
  - ✅ AT 配置读取（COM6，9600 8N1 + CRLF）：`AT+VERSION` → `+VER=JDY-29-V1.3,OTA=0169`；`AT+BAUD` → `+BAUD=4`；`AT+NAME` → `+NAME=JDY-29`；`AT+LADDR` → `+LADDR=29010100032F`；`AT+PIN` → `+PIN=123456`；`AT+ENLOG` → `+ENLOG=1`；`AT+STAT` → `+STAT=0`；裸 `AT`、小写 `at`、仅 CR/LF、无行尾、`AT+BLEEN1`/`AT+BLEEN1?` 均无回复；
  - ✅ BLE 扫描（`ble_scan.ino`，COM6，约 12 s）确认广播：ADDR `29:01:01:00:03:2f`（与 LADDR 一致）、NAME `JDY-29`、RSSI -59 dBm；广播 `02 01 06 03 02 E0 FF 0B FF 90 01 88 A0 29 01 01 00 03 2F 07 09 4A 44 59 2D 32 39` = Flags 0x06 + Service UUID FFE0 + Manufacturer Data（company 0x0190，数据 `88 A0 29 01 01 00 03 2F`）+ Complete Local Name `JDY-29`；**无自定义应用数据（无 State/距离/能量）** → 不能无连接广播传感器数据，必须 GATT 连接透传；
  - ✅ **BLE Central / GATT 测试（`ble_gatt_test.ino`，COM6，日志 `docs/logs/ble_gatt_test_20261231.txt`）**：连接 `29:01:01:00:03:2f` 成功，RSSI -39 dBm；枚举 4 个服务——`1800`（GAP，2A00/2A01/2A02/2A04 只读）、**`FFE0`（FFE1 handle 0x000C + FFE2 handle 0x000F，均 Read=0 / Write=1 / WriteNoResp=1 / Notify=1）**、`f000ffc0-0451-4000-b000-000000000000`（疑似 OTA）、`f0290001-4a44-5929-8000-4a4459464143`；订阅 FFE1 Notify 成功；UART1(GPIO17)→JDY→Notify 4 条（3 帧 11B + 1 条 22B ASCII）逐字节一致；GATT Write FFE1（withResponse=1）11B → OK → UART1(GPIO18) 收到完全一致的 11B；总计 notify=5，连接保持稳定；
  - ✅ `ble_gatt_test.ino` 已把 JDY-29 的 AT（`+VER=JDY-29-V1.3,OTA=0169`）和 BLE 广播/连接确认在同一固件里复测通过；**JDY 长时间空闲后可能不广播且 AT 无回复，断电重上电恢复**（待确认是否休眠）；
  - ✅ **LD2410C 读帧单测（`ld2410_test.ino`，COM6，日志 `docs/logs/ld2410_test_20261231.txt`）**：ESP32-S3 UART1 256000 8N1（GPIO18←雷达 UART_TX，GPIO17→雷达 UART_RX，VCC=5V，GND 共地，OUT 悬空；先拔掉 JDY 的 GPIO17/18 信号线）；10 Hz 连续上报，23B 帧 `F4 F3 F2 F1 0D 00 02 AA ... 55 00 F8 F7 F6 F5`；9 s `frames=117 valid=117 badTail=0`，12 s 抓包 122 帧有效（BOTH 103 / STATIC 19，运动/静止距离 30–82 cm，探测距离 35–42 cm，能量常为 100；日志文件共 123 条完整原始帧，含随后追加的 #123）；实测示例 `state=3(BOTH) motion=59cm/100 static=46cm/100 detect=42cm`；
  - ✅ **雷达上位机 RadarScope（测试用）已完成并真机联调**（`host/radar_scope/`，说明 [`docs/05-雷达上位机使用说明.md`](./docs/05-雷达上位机使用说明.md)）：Python 桌面（PyQt5 + PyQt-Fluent-Widgets + pyqtgraph），深/浅主题一键切换，5 KPI 卡 + 距离/能量曲线 + 半圆雷达态势 + 探测范围空间可视化 + 500 行原始帧表（行详情）+ 模拟灯效；支持串口直连（自动识别 LD2410C 原始帧 256000 / rx_receiver 日志 115200）/回放/演示、CSV 录制与回放、截图导出；新增 ESP32-S3 原始串口桥 `firmware/rx_esp32s3/radar_bridge/radar_bridge.ino`（已烧录 COM6，UART1 256000 8N1 ↔ COM6 纯二进制透传）；真机联调：COM6 采样 26 帧/10.4 Hz、`bad_tail=0`，录制 CSV → 回放正常（`docs/logs/radar_host_serial_20260101.txt`）；截图 `docs/images/radarscope-dark.png`、`radarscope-light.png`、`radarscope-demo.png`；新增**可选降噪**（`filters.py`：距离 5 帧中值 + 能量中值/EMA α=0.35 + 状态连续确认 3 帧；顶栏「降噪」开关默认关，仅作用于看板显示，原始帧表与录制保留原值；真实日志 123 帧测试：运动/静止距离抖动 -69%/-68%、运动能量 -76%、状态切换 20→6）；`python tools/protocol.py` 与 56 个 unittest 全部通过；
  - ✅ **M3 STM32 发射端固件（已构建并 ST-Link 烧录）**：`firmware/tx_stm32/`（`ld2410_parse`/`frame_encode`/`tx_schedule` 纯 C + `main.c` HAL 骨架 + `host_tests/`）：LD2410C 0x02 解析、11B 帧/CRC8、10 Hz（2027-01-01 提速）+ 状态变化补发 + State=0 心跳、RTC 窗口（`TX_WINDOW_FULL_DAY=1` 默认 24h 常开，可切回 19:00–22:00）、8 s 雷达超时故障、可选 PA4 门控；**LD2410C 自动配置（门 8/0.75–6 m、无人延时 1 s、灵敏度约出厂 70%）**；主机 MSVC 测试 **404 checks, 0 failures**；`arm-none-eabi-gcc 14.2.1 -mcpu=cortex-m3 -mthumb -Wall -Wextra -Werror` 对核心模块与 `main.c`（hal_stub）编译检查通过；**已接线并 ST-Link 烧录，COM6 真机收帧验证通过**；
  - ✅ **M4 ESP32-S3 接收端固件（最终方案：仅板载 WS2812 GPIO48，外接 LED 已取消）**：`firmware/rx_esp32s3/rx_receiver/`（`rx_receiver.ino` + `rx_protocol.h` + README）：BLE Central 连接 JDY-29（FFE0/FFE1 Notify）、A5 5A 11B 帧/CRC8/Type/State 校验与滑动重同步、板载 WS2812 RGB（State≠0 亮 + 保持 1 s、2 s 失联 2 Hz 闪）、断线重连；`arduino-cli` 编译 **err 0 / warnings 0**（Flash 633908 B 48%，RAM 28832 B 8%）；Python 仿真 200 组随机字节流解析一致；子代理审查后修复 2 项 P1（`holding` 标志避免 `millis` 长时间运行后误亮；`HAL_RTC_MspInit` 先 `HAL_PWR_EnableBkUpAccess()` + BKP 时钟再开 RTC）；**已烧录 COM6 真机验证（banner HOLD=1000ms；日志 `docs/logs/rx_receiver_onboard_1000ms_20270101.txt`）**；**2027-01-01 20:51 新增 BLE Peripheral（设备名 `HumanLamp-RX`，Nordic UART Service `6E400001` / RX `6E400002` Write / TX `6E400003` Notify）与 JDY-29 Central 并行**：`PING\n`→`PONG\n`、`STATUS\n`→当前 STATUS 行、TX 转发有效 `FRAME` 与周期 `STATUS`；`host/ble_verify_rx.py`（bleak）实测通过（MTU 256，通知含 `PONG`/`STATUS ...`/`FRAME seq=153 ...`，串口 JDY-29 接收同时正常）；编译 Flash 679932 B 51%、RAM 29184 B 8%；日志 `docs/logs/rx_receiver_ble_peripheral_20270101.txt`；
- **已完成**：需求梳理、系统方案、接线表、通信协议、PC 端协议参考实现（自测通过）、GitHub 公共仓库（<https://github.com/Yushuhello/human-presence-lamp>）、硬件采购、模块实测与身份更正、ESP32-S3 核心板资料确认（HW-678A/HW-678B）、系统流程图（`docs/diagrams/系统流程图.md`）、ESP32-S3 串口桥/探针/回环/扫描/GATT/雷达测试程序与实测日志（`docs/logs/`）、子代理代码审查与问题修复、**RadarScope 雷达上位机（串口直连/回放/演示、深/浅主题、录制回放）与雷达原始串口桥固件**。
- **待完成**：LD2410C 配置后的灵敏度/延迟与 1 s 保持实机复测（含失联 2 s 后 2 Hz 闪烁、断线重连专项）；确认 Q-02（每日 3h 定义/时段）与 Q-03（接收端供电）；M5 联调与测试；M6 验收归档。

## ⚠️ 待确认问题与关键约束

1. **链路方案（Q-05，已确认并关闭）**：采用 **BLE GATT 连接透传**——JDY-29 作 GATT Server/Peripheral，ESP32-S3 作 Central/GATT Client；**2026-12-31 22:58 GATT 枚举实测确认**服务 `FFE0`（`0000ffe0-...`）下 `FFE1`（handle 0x000C，Notify + Write + WriteNoResp）与 `FFE2`（handle 0x000F，同属性）；选 `FFE1` 做 Notify 收 + Write 发。载荷仍是同一 11 字节应用层帧（见 `docs/04`）。已验证：JDY-29 广播无自定义应用数据，因此“无连接广播传感器数据”不可行。
2. **Q-02：“每天启动时间为 3h”的含义**：暂按“每天连续工作 3 小时（默认 19:00–22:00，可配置）”规划；若理解为“每天启动 3 次”，需调整定时方案。
3. **Q-03：接收端是否电池供电**：暂按 USB 5V 供电规划，待确认。
4. **硬件关键约束**：
   - JDY 载板 **VCC 必须接 5V（3.6–6V）**，只给 3.3V 不启动；信号 IO 为 3.3V 电平，GND 共地。
   - 接收端板型为 **ESP32-S3 核心板 HW-678A/HW-678B**（ESP32-S3-WROOM-1；HW-678A 16M Flash/8M PSRAM，HW-678B 8M/2M；36 IO；板载 WS2812 RGB=GPIO48；双 Type-C：丝印 **COM**=CH343 USB-UART→**COM6**，USB-OTG=原生 USB；`5Vin` 需 IN-OUT 短接或焊 0Ω 才输出 5V）。外接 LED：GPIO4 → 220Ω → LED → GND，高电平点亮。
   - 运行时/调试串口用 **COM6**（CH343，VID:PID `1A86:55D3`，115200），构建选项 `USBMode=default,CDCOnBoot=default,UploadMode=default`（UART0 输出）；原生 USB 口（旧 COM3 方案）已作废。
   - 发射端接线：STM32 USART2 接 LD2410C（PA3←雷达 TX，PA2→雷达 RX，雷达 UART 256000 8N1，VCC 5V/建议 5V/>200mA）；USART1 PA9=TX→JDY RXD、PA10=RX←JDY TXD；JDY 载板 VCC=5V、GND=GND、IO 3.3V、默认 9600 8N1。
   - ESP32-S3 串口测试接线：GPIO17(UART1 TX)→JDY RXD、GPIO18(UART1 RX)←JDY TXD、JDY VCC→5V、GND 共地。
5. **资料缺口与实测结论**：JDY-29 完整 AT 手册仍缺（仅实测读配置指令，未验证修改类指令）；`docs/manuals/` 的 JDY-31 V1.3 SPP 手册仅存档参考。GATT 服务/特征/句柄/属性已由 `ble_gatt_test.ino` 枚举确认（见上）；其他服务为 `1800` GAP、`f000ffc0-...`（疑似 OTA）、`f0290001-...`。

## 许可证

MIT License，见 [`LICENSE`](./LICENSE)。
