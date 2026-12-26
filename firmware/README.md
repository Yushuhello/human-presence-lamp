# firmware 目录说明

固件尚未开始编写（当前处于 M0 规划完成、M1 物料准备阶段）。计划结构：

```
firmware/
├── tx/          # 发射端：STM32F103C8T6 + LD2410C + 蓝牙模块（原方案 JDY-31B）
│   ├── bsp_uart.c/h      # USART1=蓝牙(9600)，USART2=雷达(256000)
│   ├── ld2410c.c/h       # 雷达帧解析（F4F3F2F1...F8F7F6F5）
│   ├── protocol.c/h      # 11 字节无线帧 + CRC8（与 tools/protocol.py 一致）
│   ├── rtc_sched.c/h     # RTC 闹钟 + 每日 3h 窗口
│   └── power.c/h         # 雷达电源门控（Phase 2）
└── rx/          # 接收端：STM32F103C8T6 + 蓝牙模块 + LED
    ├── bsp_uart.c/h      # USART1 接收 + 环形缓冲
    ├── protocol.c/h      # 解包 + CRC8 校验
    └── led.c/h           # 点亮 / 保持 5s / 2s 超时 / 失联闪烁
```

开发工具建议：Keil MDK（STM32F1 设备包）或 STM32CubeIDE；HAL 库 + LL 均可，保持模块划分清晰即可。

协议与参数以 [`../docs/04-通信协议设计.md`](../docs/04-通信协议设计.md) 为准；先用 [`../tools/protocol.py`](../tools/protocol.py) 做 PC 端对照测试，再写单片机代码。
