# M3 发射端固件（STM32F103C8T6 + LD2410C + JDY-29）

本目录为 M3 发射端固件源码：STM32F103C8T6 通过 USART2 读取 LD2410C 普通模式上报帧，按
RTC 每日窗口调度，经 USART1 把 11 字节应用层帧写入 JDY-29（BLE GATT 透传至 ESP32-S3 接收端）。
协议以 [`docs/04-通信协议设计.md`](../../docs/04-通信协议设计.md) 与
[`tools/protocol.py`](../../tools/protocol.py) 为准，接线以
[`docs/03-接线说明.md`](../../docs/03-接线说明.md) 为准。

## 文件说明

| 文件 | 说明 | 依赖 |
|---|---|---|
| `ld2410_parse.h/.c` | LD2410C 流式帧解析（`F4 F3 F2 F1 \| len(2B LE) \| data \| F8 F7 F6 F5`，普通模式 `0x02` 13B 负载；工程模式/非法负载/坏尾/假帧头重同步，语义与 `protocol.py:scan_ld2410c_frames` 一致） | 纯 C99，无 HAL |
| `frame_encode.h/.c` | CRC8（poly 0x07, init 0x00, MSB first）与 11 字节帧编码/解包校验 | 纯 C99，无 HAL |
| `tx_schedule.h/.c` | 窗口判断、10 Hz 周期、状态变化立即补发、State=0 心跳、8 s 雷达超时故障标志 | 纯 C99，无 HAL |
| `main.c` | STM32Cube HAL 风格主程序骨架：时钟/GPIO/RTC/USART/中断/主循环/PA4 门控 | STM32F1 HAL |
| `host_tests/` | 主机 C 测试、`gen_vectors.py`（从 `tools/protocol.py` 生成期望向量）、MSVC/gcc 脚本、arm 交叉编译检查脚本、`hal_stub/`（仅 main.c 语法检查用） | gcc/clang 或 MSVC cl、python、arm-none-eabi-gcc |

## 引脚与参数

| 功能 | 引脚 | 参数 |
|---|---|---|
| LD2410C 串口 | USART2：PA3 = RX ← 雷达 TX；PA2 = TX → 雷达 RX | 256000 8N1，PA3 单字节 RX 中断 + 256B 环形缓冲 |
| JDY-29 串口 | USART1：PA9 = TX → JDY RXD；PA10 = RX ← JDY TXD | 9600 8N1，11 字节阻塞发送（≈11.5 ms，超时 50 ms） |
| 板载 LED | PC13（低电平点亮） | 窗口内亮，窗口外灭 |
| 雷达电源门控（Phase 2） | PA4（高 = NPN 导通 = PMOS 导通 = 雷达得电） | 默认关闭，编译宏 `TX_RADAR_POWER_GATE=1` 开启 |
| 雷达 OUT（可选） | PA0 | 未使用（软件以串口帧为准） |
| 烧录/调试 | PA13 SWDIO / PA14 SWCLK | ST-Link SWD |

- 时钟：Blue Pill HSE 8 MHz × PLL9 = 72 MHz；AHB 72 MHz，APB1 36 MHz（USART2），APB2 72 MHz（USART1）；
  RTC 时钟源 LSE 32.768 kHz，异步预分频 127 / 同步预分频 255 → 1 Hz。若板子没有 LSE 晶振需改为 LSI 并调整预分频。
- 默认窗口（`tx_schedule.h` 宏）：每天 `19:00`–`22:00`（`TX_WINDOW_START_HOUR/MINUTE`、`TX_WINDOW_END_HOUR/MINUTE`）；
  支持跨午夜窗口（start > end）。参数不重新编译也可通过 `-D` 覆盖。
- **测试期 24 h 窗口**：`TX_WINDOW_FULL_DAY` 当前默认为 **1**（合法时间恒开，`Flags.bit0` 恒为 1，PC13 常亮），方便随时联调；定稿恢复 3 h 时改为 0 或编译加 `-DTX_WINDOW_FULL_DAY=0`。2027-01-01 12:08 已构建烧录并实测（主机测试 404 checks 0 failures；Flash 8228 B/12.55%，RAM 2008 B/9.80%；12:08 在旧窗口时段外仍收到 FRAME seq=77..90 flags=0x01）。

## 应用层帧与行为（已对照 `tools/protocol.py`）

11 字节定长：`A5 5A 01 seq state dist_lo dist_hi movE staE flags crc8`

| 偏移 | 字段 | 取值 |
|---|---|---|
| 0-1 | Header | `A5 5A` |
| 2 | Type | `01`（雷达上报） |
| 3 | Seq | 0–255 循环递增，每成功发送一帧 +1 |
| 4 | State | 0 无人 / 1 运动 / 2 静止 / 3 运动+静止，直接取 LD2410C 目标状态 |
| 5-6 | Distance | LD2410C **探测距离**（`detection_distance_cm`，偏移 9–10）小端 |
| 7 | MovingEnergy | 运动能量 0–100（越界钳位到 100；协议要求 0–100） |
| 8 | StaticEnergy | 静止能量 0–100（同上） |
| 9 | Flags | bit0=工作窗口；bit1=雷达 8 s 无有效数据/超时；其余 0 |
| 10 | CRC8 | 对偏移 2..9（8 字节）计算：poly 0x07、init 0x00、MSB first、无反射、无输出异或 |

调度规则（`tx_schedule.c`）：

- **LD2410C 自动配置（2027-01-01 新增，`radar_config.c`）**：上电初始化 USART2 后发送标准帧命令——最大运动/静止门=8（0.75–6 m）、无人持续时间=1 s、9 门灵敏度为 2027-01-01 静置底噪标定结果（运动 `29,21,18,17,13,14,12,13,16`；静止 `8,8,18,16,13,11,14,12,11`，见 `docs/06-雷达底噪标定说明.md`），并解析 ACK 计数 `g_radar_cfg_acks/g_radar_cfg_failures`；配置失败不阻塞发送。
- 窗口内每 **100 ms（10 Hz）** 一帧（2027-01-01 由 5 Hz 提速，匹配 LD2410C 约 10 Hz 原生上报）；即使 `State=0` 也持续发送心跳帧（`Flags.bit0=1`）。
- `State` 变化立即补发一帧（不必等 100 ms）；故障标志变化也立即补发。下一次周期从该次发送重新计时。
- **8 s** 无合法 LD2410C 帧 → `Flags.bit1=1`，`State=0`、距离/能量清零；收到新合法帧后清除故障并立即补发。
- 进入窗口：立即发一帧 `State=0` 心跳；丢弃上一窗口旧数据并给雷达启动 8 s 宽限（期间 `Flags.bit1=0`）。
- 窗口外：不发送，主循环丢弃 USART2 字节。LD2410C 配置命令在 USART2 初始化后发送（`radar_config.c`，包含底噪标定灵敏度）；Phase 1 雷达 5V 常接。
- 状态变化不做软件消抖/延时滤波，避免违背“状态变化立即发送”的协议要求；输入滤波体现为帧头/长度/帧尾/负载/状态/能量范围校验与 8 s 超时。

## 上板实测状态（2027-01-01）

- ✅ ST-Link 烧录成功、PC13 亮；RTC 默认 19:00–22:00 窗口，2027-01-01 10:45 SWD 读取时窗口开放。
- ✅ 供电约束：STM32 板子 5V 引脚没有升压/限流，只直连 USB 5V；ST-Link 3.3V 供电时 5V 引脚仅约 2.x V（倒灌虚电），雷达与 JDY-29 都不启动。必须给板子接 **USB 5V 或外部 5V**，5V 同时供 LD2410C 与 JDY-29 载板 VCC，并共地。
- ✅ 24 h 测试窗口（2027-01-01 12:08）：`TX_WINDOW_FULL_DAY=1` 构建并 ST-Link 烧录校验通过；主机测试 404 checks 0 failures；ESP32-S3 COM6 日志持续收到 FRAME（seq 77..90，flags=0x01，state=3）。
- ✅ **发送周期提速到 10 Hz（2027-01-01 16:57）**：`TX_PERIOD_MS` 200→100 ms；主机测试 404 checks 0 failures；构建 Flash 8228 B / RAM 2008 B；ST-Link 烧录校验通过；COM6 实测 5 s 52 帧（10.4 Hz），帧间隔中位数 100 ms（0/120 ms 抖动来自缓冲/串口合并）。
- ✅ 雷达输入 + 全链路（2027-01-01 11:22，当时为 5 Hz）：SWD 曾验证 USART1 以 5 Hz 发送合法 11B 心跳帧；供电修复后 PC BLE（bleak）连接 JDY-29 的 FFE0/FFE1 Notify，5 s 收到 29 帧（seq 182..210 连续，CRC 失败 0），帧内 distance=127 cm、staticEnergy=4–5、state=0、flags=0x01 → LD2410C→USART2 解析→USART1→JDY-29→BLE Notify 全链路通过。注意一次 Notify 可能合并多帧或拆开单帧（首测见过 120 B/45 B），接收端必须按 `A5 5A` + 11 字节 + CRC8 流式重组。
- ⚠️ 雷达前当时无运动目标（state=0，静止能量 4–9 为底噪/边界读数）；State≠0 的点亮联动需在 M4 实机 + 人晃动手时验证。
- 日志：`docs/logs/stm32_swd_test_20270101.txt`、`docs/logs/ble_end_to_end_20270101.txt`。

## 主机测试

`host_tests/gen_vectors.py` 调用 `tools/protocol.py` 生成 `protocol_vectors.h`（6 组 11B 帧向量 + 2 组 LD2410C 帧）。
`test_core.c` 覆盖：CRC8 标准校验值、组帧/解包/坏帧拒绝/钳位、LD2410C 手册示例帧与实测风格帧、半帧/垃圾字节/坏尾/假帧头/工程帧/非法负载重同步、窗口边界、10 Hz 周期、状态变化立即补发、State=0 心跳、8 s 超时故障与恢复、窗口重入宽限、调度→组帧端到端对照。

```bash
# 有 gcc/clang 时
sh firmware/tx_stm32/host_tests/run_tests.sh

# Windows 无 gcc 时用 MSVC BuildTools（本机验证方式）
firmware\tx_stm32\host_tests\run_tests_msvc.bat

# 只校验向量与 tools/protocol.py 一致
python firmware/tx_stm32/host_tests/gen_vectors.py --check

# arm-none-eabi-gcc 交叉编译检查（核心模块 + main.c 对 hal_stub；不链接）
sh firmware/tx_stm32/host_tests/check_arm.sh
```

本机环境实测记录（2027-01-01）：没有主机 `gcc/clang/make`；`arm-none-eabi-gcc 14.2.1` 可用；MSVC BuildTools 14.44 `cl.exe` 可用。
因此主机测试实际用 **MSVC cl.exe** 编译运行通过（同一份 C99 源码，`run_tests.sh` 的 gcc 命令未在本机执行）；
核心模块 + `main.c` 已用 `arm-none-eabi-gcc` 编译为 Cortex-M3 目标文件通过（`main.c` 仅对 `hal_stub` 语法/类型检查）。

## STM32 构建与烧录

完整固件已用 arm-none-eabi-gcc 14.2.1 + STM32CubeF1 HAL/CMSIS 构建，并通过 ST-Link 烧录校验（2027-01-01 09:53）。

### 1. 构建

前置：`arm-none-eabi-gcc` 在 PATH；准备 STM32CubeF1（含两个子模块 `cmsis_device_f1`、`stm32f1xx_hal_driver`）：

```bash
git clone --filter=blob:none --sparse --depth 1 https://github.com/STMicroelectronics/STM32CubeF1.git
cd STM32CubeF1
git sparse-checkout set --no-cone 'Drivers/CMSIS/Include/**'
git clone --depth 1 https://github.com/STMicroelectronics/cmsis_device_f1.git Drivers/CMSIS/Device/ST/STM32F1xx
git clone --depth 1 https://github.com/STMicroelectronics/stm32f1xx_hal_driver.git Drivers/STM32F1xx_HAL_Driver
```

然后构建：

```bash
cd firmware/tx_stm32
CUBE_F1=C:/path/to/STM32CubeF1 sh build.sh
```

- 本机可用 `CUBE_F1=C:/Users/123/.cache/stm32cube/STM32CubeF1`（已含上述两个子模块，commit `c8e9a4a` / `a56ee24`）。
- `build.sh` 在工程路径含中文时自动复制源码到 ASCII 临时目录编译（Windows 版 arm-none-eabi-gcc 不支持中文路径参数），再把产物拷回 `build/`。
- 产出：`build/tx_stm32.elf / .bin / .hex`；链接脚本 `linker/STM32F103C8TX_FLASH.ld`（64K Flash / 20K RAM）；HAL 配置 `stm32f1xx_hal_conf.h`。
- 实测（2027-01-01）：`FLASH 8244 B / 64 KB (12.58%)`，`RAM 2008 B / 20 KB (9.80%)`。
- 相对最初骨架修正：F103 HAL 无 `RCC_OscInitTypeDef.HSEPredivValue`（仅 F105/107 互联型有）；F1 RTC 只有单预分频器（`AsynchPrediv=32767` 得 1 Hz，`OutPut=RTC_OUTPUTSOURCE_NONE`）；F1 无 `__HAL_PWR_VOLTAGESCALING_CONFIG`。

### 2. 烧录（ST-Link SWD，已确认并实测）

接线：ST-Link `SWDIO→PA13`、`SWCLK→PA14`、`GND→GND`、`3.3V→3.3V`（ST-Link 3.3V 与板子 USB 5V 不要同时供电；`BOOT0=0`）。

```bash
cd firmware/tx_stm32
sh flash_stlink.sh probe   # 可选：探测目标（应显示 STM32F1xx_MD / chipid 0x410）
sh flash_stlink.sh         # st-flash --reset write build/tx_stm32.bin 0x08000000
```

- `STLINK_BIN` 默认 `C:/Users/123/.cache/stlink/stlink-1.9.0-x86_64-w64-mingw32/bin`（stlink v1.9.0 Windows 工具 `st-info.exe` / `st-flash.exe`），可用环境变量覆盖。
- 实测连接：ST-Link V2 `VID 0483:PID 3748`，固件 V2J37S7，SERNUM `37FF71064E5734368F1C1A43`；目标 `STM32F1xx_MD`，chip_id `0x410`，20 KiB SRAM，报告 128 KiB Flash；`st-flash` 写入后自带校验输出 `Flash written and verified! jolly good!`。
- 备选串口 ISP（`BOOT0=1`，USART1 PA9/PA10 需经 USB-TTL 且与 JDY-29 断开）未实测。
- 上电预期：LSE 32.768 kHz 起振且 RTC 初始化成功时，备份域无电池的默认时间落在窗口起点 19:00，PC13 LED 点亮（低电平点亮）；若 LED 不亮且无串口输出，先检查 LSE 是否焊接/起振（见下节）。

## 已知限制 / 待确认

- **RTC 掉电保持**：STM32F103C8T6 Blue Pill 通常无 VBAT 电池；备份域掉电后 `MX_RTC_Init` 会把 RTC 复位为默认 `2026-01-01 19:00:00`（故意落在窗口起点便于台架立即发包）。实际按真实时间运行需给 VBAT 接纽扣电池/超级电容，或在调试器中设置当前时间；否则每次冷启动后窗口相对上电时间偏移。
- **LSE 依赖**：假定 Blue Pill 焊有 32.768 kHz 晶振；若 LSE 起振失败 `Error_Handler()` 停住，需按实际板子改 LSI。
- **完整构建/烧录已验证（2027-01-01）**：`build.sh` 用 arm-none-eabi-gcc 14.2.1 完整链接生成 `.elf/.bin/.hex`；`st-flash` 经 ST-Link 写入并通过内部回读校验。已接 LD2410C/JDY-29 并完成全链路联调（2027-01-01 11:22，见上）。
- **PA4 门控未实测**：Phase 2 电路按 `docs/03` 高电平有效；启用门控后窗口重开给 8 s 宽限等待雷达启动。默认 `TX_RADAR_POWER_GATE=0`（Phase 1 雷达 5V 常接，窗口外仅停止读取/发送）。
- **LD2410C 配置命令**未实现：不发送配置帧，仅解析默认普通模式上报。
- **发送失败**：`HAL_UART_Transmit` 超时/失败时该帧丢弃（seq 已消耗），下一周期继续；未做 JDY 断线检测/重连（接收端用 2 s 无帧判失联）。
- **主机测试编译器差异**：本机用 MSVC 运行通过，未在本机用 gcc 实际编译；源码为严格 C99，`run_tests.sh` 供有 gcc 的环境使用。

- ✅ **LD2410C 参数配置集成 + 最终固件烧录（2027-01-01 19:32）**：`radar_config.c` 已接入 `main.c`（门 8/6 m、无人延时 1 s、灵敏度≈70%）；MSVC 主机测试 **404 checks, 0 failures**；arm-none-eabi 构建成功（Flash 9264 B / RAM 2004 B）；ST-Link 烧录校验通过；COM6 收到 10 Hz 帧（`docs/logs/rx_receiver_onboard_1000ms_20270101.txt` 同期验证 TX 持续发帧）。
