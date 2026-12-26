# firmware 目录说明

当前处于 **M2 模块单测** 阶段。接收端已确定为 ESP32-S3（BLE 扫描/连接 + 直驱 LED）；发射端固件（STM32F103C8T6）尚未开始编写。

## 已有代码（ESP32-S3 调试 / 接收端方向）

| 路径 | 说明 | 状态 |
|---|---|---|
| `rx_esp32s3/ble_scan/ble_scan.ino` | BLE 主动扫描：打印地址/名称/RSSI/广播类型/原始载荷/厂商数据/服务 UUID/服务数据 | ✅ 已烧录验证（可扫到周围 7 个 BLE 设备） |
| `rx_esp32s3/jdy_bridge/jdy_bridge.ino` | USB-CDC 115200 ↔ UART1 9600 8N1 透明桥（GPIO17→JDY RXD，GPIO18←JDY TXD），用于无 USB-TTL 时配置 JDY-31B | ✅ 已烧录，开机横幅验证 |
| `rx_esp32s3/jdy_probe/jdy_probe.ino` | UART 探针 v3：9600 多种命令/行尾（CRLF、CR、LF、无行尾）、8N1/8E1/8O1 校验位、波特率扫描；之后转入 9600 桥模式 | ✅ 已编译，复测中 |
| `rx_esp32s3/uart_diag/uart_diag.ino` | UART1 内部回环自检（验证 ESP32-S3 USB↔UART1 通路） | ✅ 已烧录验证 |

### ESP32-S3 工具链与烧录参数

- core：Arduino-ESP32 **4.0.0**；`arduino-cli`：`C:/Users/123/.local/bin/arduino-cli.exe`，配置 `D:/Apps/Arduino15/arduino-cli.yaml`。
- FQBN：`esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,UploadMode=default`。
- Arduino IDE 等价设置：**USB Mode = Hardware CDC and JTAG**，**USB CDC On Boot = Enabled**（否则 `Serial` 不会出现 COM 口）。
- 本机串口：COM3（芯片原生 USB Serial/JTAG，VID:PID `303A:1001`），串口监视器 115200。
- 接线：ESP32-S3 GPIO17(UART1 TX)→JDY-31B RXD，GPIO18(UART1 RX)←JDY-31B TXD，5V→JDY VCC，GND→GND，EN→3V3（高电平使能/AT；若无效可试悬空），STATE 悬空。

## 待编写（计划）

```
firmware/
├── tx/                        # 发射端：STM32F103C8T6 + LD2410C + JDY-31B
│   ├── bsp_uart.c/h           # USART1=蓝牙(9600)，USART2=雷达(256000)
│   ├── ld2410c.c/h            # 雷达帧解析（F4F3F2F1...F8F7F6F5，仅类型 0x02）
│   ├── protocol.c/h           # 11 字节无线帧 + CRC8（与 tools/protocol.py 一致）
│   ├── rtc_sched.c/h          # RTC 闹钟 + 每日 3h 窗口
│   └── power.c/h              # 雷达电源门控（Phase 2）
└── rx_esp32s3/                # 接收端 ESP32-S3（M4 正式接收端固件待写）
    └── (规划) ble_scan.c / frame.c / led.c  # BLE 收帧 + 11B 解析/CRC + GPIO4 LED 保持/超时
```

协议与参数以 [`../docs/04-通信协议设计.md`](../docs/04-通信协议设计.md) 为准；PC 端对照自测：

```bash
python ../tools/protocol.py   # 应输出 all self-tests passed
```

STM32 开发工具建议：Keil MDK（STM32F1 设备包）或 STM32CubeIDE；ESP32-S3 使用 Arduino-ESP32 core 4.0.0（`arduino-cli` 或 Arduino IDE）。
