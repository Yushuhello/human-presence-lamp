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
| `tx_schedule.h/.c` | 窗口判断、5 Hz 周期、状态变化立即补发、State=0 心跳、8 s 雷达超时故障标志 | 纯 C99，无 HAL |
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

- 窗口内每 **200 ms（5 Hz）** 一帧；即使 `State=0` 也持续发送心跳帧（`Flags.bit0=1`）。
- `State` 变化立即补发一帧（不必等 200 ms）；故障标志变化也立即补发。下一次周期从该次发送重新计时。
- **8 s** 无合法 LD2410C 帧 → `Flags.bit1=1`，`State=0`、距离/能量清零；收到新合法帧后清除故障并立即补发。
- 进入窗口：立即发一帧 `State=0` 心跳；丢弃上一窗口旧数据并给雷达启动 8 s 宽限（期间 `Flags.bit1=0`）。
- 窗口外：不发送，主循环丢弃 USART2 字节。LD2410C 配置命令未实现（只读取+解析默认普通模式上报，模块默认即为普通模式 10 Hz 上报）；Phase 1 雷达 5V 常接。
- 状态变化不做软件消抖/延时滤波，避免违背“状态变化立即发送”的协议要求；输入滤波体现为帧头/长度/帧尾/负载/状态/能量范围校验与 8 s 超时。

## 主机测试

`host_tests/gen_vectors.py` 调用 `tools/protocol.py` 生成 `protocol_vectors.h`（6 组 11B 帧向量 + 2 组 LD2410C 帧）。
`test_core.c` 覆盖：CRC8 标准校验值、组帧/解包/坏帧拒绝/钳位、LD2410C 手册示例帧与实测风格帧、半帧/垃圾字节/坏尾/假帧头/工程帧/非法负载重同步、窗口边界、5 Hz 周期、状态变化立即补发、State=0 心跳、8 s 超时故障与恢复、窗口重入宽限、调度→组帧端到端对照。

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

`main.c` 是应用层骨架，不含 STM32CubeF1 HAL 源码、CMSIS 设备头、启动文件与链接脚本（本机未安装/未找到 STM32CubeF1 HAL，完整固件链接**未验证**）。接入方式二选一：

1. **STM32CubeIDE / CubeMX 工程（推荐）**：新建 STM32F103C8Tx 工程，启用 USART1(Asynchronous 9600)、USART2(Asynchronous 256000, 全局中断)、RTC(LSE, 24h)、PC13 GPIO_Output，然后把本目录 `ld2410_parse.*`、`frame_encode.*`、`tx_schedule.*` 与 `main.c` 加入工程：
   - 若 CubeMX 已生成 `SystemClock_Config`/`MX_*_Init`/`HAL_UART_MspInit`/`stm32f1xx_it.c`，保留 CubeMX 生成的时钟/外设初始化，把 `main.c` 中的业务主循环与回调合并进去，并删除重复定义；
   - 或直接用 `main.c` 替换 `Core/Src/main.c`，并在工程中定义 `TX_EXTERNAL_IRQ_HANDLERS=1` 避免与 `stm32f1xx_it.c` 的 `SysTick_Handler`/`USART2_IRQHandler` 重名（或删除 `main.c` 末尾对应段）。
   - 需确保 HAL 配置启用 `HAL_UART_MODULE_ENABLED`、`HAL_RTC_MODULE_ENABLED`、`HAL_GPIO_MODULE_ENABLED`、`HAL_PWR_MODULE_ENABLED`、`HAL_RCC_MODULE_ENABLED`、`HAL_CORTEX_MODULE_ENABLED`。
2. **命令行 arm-none-eabi-gcc**：需要自行提供 STM32CubeF1 HAL 驱动 + CMSIS + `startup_stm32f103xb.s` + 链接脚本（Flash 64K / RAM 20K），示例（目录按实际路径替换）：

```bash
arm-none-eabi-gcc -mcpu=cortex-m3 -mthumb -std=c99 -Os -Wall -Wextra \
  -DSTM32F103xB -DUSE_HAL_DRIVER -DTX_EXTERNAL_IRQ_HANDLERS=0 \
  -I path/to/CMSIS/Device/ST/STM32F1xx/Include -I path/to/CMSIS/Include \
  -I path/to/STM32F1xx_HAL_Driver/Inc -I firmware/tx_stm32 \
  firmware/tx_stm32/main.c firmware/tx_stm32/ld2410_parse.c \
  firmware/tx_stm32/frame_encode.c firmware/tx_stm32/tx_schedule.c \
  path/to/hal_src/*.c path/to/startup_stm32f103xb.s \
  -T path/to/STM32F103C8Tx_FLASH.ld -Wl,--gc-sections -specs=nano.specs -specs=nosys.specs \
  -o build/tx_stm32.elf
```

烧录方式（尚未在真机确认）：ST-Link SWD（`PA13`/`PA14`/`GND`/`3.3V`，`st-flash write build/tx_stm32.bin 0x08000000` 或 CubeProgrammer）为主；串口 ISP（`BOOT0=1`，USART1 PA9/PA10 需经 USB-TTL 且与 JDY-29 断开）为备选。注意 ST-Link 3.3V 与板子 USB 5V 不要同时供电。

## 已知限制 / 待确认

- **RTC 掉电保持**：STM32F103C8T6 Blue Pill 通常无 VBAT 电池；备份域掉电后 `MX_RTC_Init` 会把 RTC 复位为默认 `2026-01-01 19:00:00`（故意落在窗口起点便于台架立即发包）。实际按真实时间运行需给 VBAT 接纽扣电池/超级电容，或在调试器中设置当前时间；否则每次冷启动后窗口相对上电时间偏移。
- **LSE 依赖**：假定 Blue Pill 焊有 32.768 kHz 晶振；若 LSE 起振失败 `Error_Handler()` 停住，需按实际板子改 LSI。
- **完整 STM32 构建/烧录未验证**：本机缺少 STM32CubeF1 HAL 包、启动文件、链接脚本；`main.c` 仅通过 `hal_stub` 语法/类型检查，未生成 `.elf/.bin`，未上真机。烧录与实机联调（雷达真实字节流 → JDY-29 Notify → ESP32-S3）待 M3 硬件阶段完成。
- **PA4 门控未实测**：Phase 2 电路按 `docs/03` 高电平有效；启用门控后窗口重开给 8 s 宽限等待雷达启动。默认 `TX_RADAR_POWER_GATE=0`（Phase 1 雷达 5V 常接，窗口外仅停止读取/发送）。
- **LD2410C 配置命令**未实现：不发送配置帧，仅解析默认普通模式上报。
- **发送失败**：`HAL_UART_Transmit` 超时/失败时该帧丢弃（seq 已消耗），下一周期继续；未做 JDY 断线检测/重连（接收端用 2 s 无帧判失联）。
- **主机测试编译器差异**：本机用 MSVC 运行通过，未在本机用 gcc 实际编译；源码为严格 C99，`run_tests.sh` 供有 gcc 的环境使用。
