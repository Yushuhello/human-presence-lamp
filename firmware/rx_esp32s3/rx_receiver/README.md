# M4 接收端固件 `rx_receiver`（ESP32-S3 BLE Central + Peripheral）

> 目标硬件：ESP32-S3 核心板 **HW-678A / HW-678B**（COM 口 CH343 → **COM6**，UART0 输出构建）
> 对应协议：[`docs/04-通信协议设计.md`](../../../docs/04-通信协议设计.md)、参考实现 [`tools/protocol.py`](../../../tools/protocol.py)
> 实测依据：[`ble_gatt_test.ino`](../ble_gatt_test/ble_gatt_test.ino)（Arduino-ESP32 core 4.0.0 BLE API，FFE0/FFE1 Notify 已验证）

## 1. 功能与文件

| 文件 | 说明 |
|---|---|
| `rx_receiver.ino` | BLE Central 扫描/连接 JDY-29 → 枚举 FFE0/FFE1 → 订阅 Notify → 环形缓冲 → 主循环解析/日志 + 断线重连；同时作 BLE Peripheral（设备名 `HumanLamp-RX`，Nordic UART Service）向 PC 转发帧与 STATUS、响应行命令；LED 由独立 FreeRTOS 任务每 20 ms 刷新 |
| `rx_protocol.h` | 纯 C 逻辑：CRC8、11 字节帧校验、A5 5A 滑动窗口字节流解析、LED 状态机（不依赖 Arduino，可主机测试） |
| `README.md` | 本说明 |

链路：ESP32-S3 作 **Central / GATT Client**，扫描并按地址 `29:01:01:00:03:2f` 或名称 `JDY-29` 匹配；连接后枚举服务 **FFE0**、特征 **FFE1**（实测 handle `0x000C`，Notify=1）并订阅 Notify。JDY-29 是发射端 STM32 侧的透传模块，**接收端不需要也不应把 UART 接到 JDY-29**（仅 BLE GATT）。

## 2. 接线

### 2.1 接收端（ESP32-S3）

| 器件引脚 | 接到 ESP32-S3 / 电源 | 说明 |
|---|---|---|
| ESP32-S3 供电/烧录 | **COM 口 Type-C（CH343 → COM6）** USB 5V | 不要用 USB-OTG 口烧录（旧 COM3 方案已作废） |
| 灯效 | **板载 WS2812 RGB（GPIO48，内置）** | 最终方案：无条件驱动（开机自检 200 ms + 状态灯，暖黄绿）；外接 LED（原 GPIO4）方案已取消 |
| 其他普通 GPIO | — | 避开 GPIO0/3/45/46（启动配置脚）和 GPIO19/20（USB D-/D+） |

```
ESP32-S3 HW-678A/B
板载 WS2812 RGB = GPIO48（内置，无需外接）
COM Type-C (CH343) ──── PC USB（COM6, 115200 日志/烧录）
```

- 灯效使用板载 WS2812 RGB（GPIO48，内置，单线数据驱动，无需外接 LED/限流电阻）。

### 2.2 JDY-29（发射端 STM32 侧，接收端不接线）

| JDY-29 载板引脚 | 接到 | 说明 |
|---|---|---|
| **VCC** | **5V**（3.6–6V） | ⚠️ **必须 5V，3.3V 不启动**；由发射端 5V 电源供电（若借用 ESP32-S3 板的 5V，需用 USB VBUS 或已把 `5Vin` 的 IN-OUT 短接/焊 0Ω；GPIO 只能输出 3.3V） |
| **GND** | 发射端 GND | 与 STM32/雷达共地；接收端与发射端各自 USB 供电，**无需共地** |
| RXD / TXD | 发射端 STM32 USART1 PA9/PA10（9600 8N1） | 接发射端 STM32，**不接 ESP32-S3 的 GPIO17/18**（本固件不用 UART1） |
| EN / STATE | 保持现有接法（悬空或 3V3） | 未验证其他接法 |

- 发射端窗口内 10 Hz（100 ms，2027-01-01 提速）发帧、State=0 也发心跳；接收端靠心跳区分“无人”与“失联”。
- 调试 JDY-29 的 AT 配置时请另行烧录 `jdy_bridge.ino`，测完烧回本固件；本固件不使用 AT 指令。

### 2.3 LP 引脚提醒

- 板载 WS2812 RGB 接 **GPIO48**（内置；外接 LED 方案已取消，无需外接引脚）。
- 外接 LED 原方案（GPIO4，RTC/LP GPIO 域）已取消；若未来启用外接 LED，避开 GPIO0/3/45/46（strapping 启动脚）和 GPIO19/20（USB）。

## 3. LED 行为与协议校验

| 条件 | 板载 WS2812 RGB（GPIO48） | `link_lost`/日志 |
|---|---|---|
| 合法帧且 `State != 0` | **立即点亮**，刷新保持计时 `HOLD=1000 ms` | 链路正常 |
| 合法帧且 `State == 0`，保持计时未到（默认 1 s） | 保持点亮（State=0 不刷新保持计时） | 链路正常 |
| 合法帧且 `State == 0`，保持计时到期（`now >= hold_until`） | 熄灭 | 链路正常 |
| 距最近合法帧 **≥ 2000 ms**（`LINK_TIMEOUT_MS=2000`） | 熄灭并按 **2 Hz 闪烁**：亮 250 ms / 灭 250 ms（周期 500 ms） | `linkLost=true` |
| 恢复合法帧 | 立即退出闪烁，按上表重新计算 | `linkLost=false` |
| CRC 错 / 非 0x01 Type / State>3 / 垃圾字节 | 忽略，不刷新保持计时也不刷新 `last_valid` | 不变 |

- 上电后尚无合法帧时 `last_valid=0`：前 2 s LED 灭，2 s 后进入失联 2 Hz 闪烁，直到收到合法帧。
- 协议帧（11 字节）：`A5 5A | Type=0x01 | Seq | State | DistL DistH | MovE | StaE | Flags | CRC8`；距离小端 cm；CRC8 多项式 `0x07`、初值 `0x00`、MSB first、覆盖偏移 2..9（8 字节），与 `tools/protocol.py` 一致；`State>3` 按非法候选项处理（与 `unpack_report` 一致）。
- 字节流解析（`rx_protocol.h`）：逐字节入 16 B 滑动窗口；先同步 `A5 5A`，不足 11 B 等待；凑齐后按 CRC → Type → State 顺序校验；候选失败后移 **1 字节**继续找帧头（假帧头/坏 CRC/坏 Type 不会卡死后续真帧）；尾字节 `A5` 保留为可能的帧头前缀。兼容 BLE Notify 分包/多帧拼接/任意垃圾字节。
- BLE 回调 `onNotify` 只把字节写入 512 B 环形缓冲（临界区保护，满则丢弃并累加 `ringDrop`），**不调用 Serial/不阻塞**；解析、LED 立即响应与日志全部在主循环完成。LED 独立任务每 20 ms 刷新，因此 6 s 扫描/8 s 连接阻塞期间仍能正确保持/超时/闪烁。
- 串口日志（115200，主循环打印）：`SCAN:`、`CONNECT:`、`EVENT:`、每帧 `FRAME seq=.. state=.. dist=..cm movE=.. staE=.. flags=0x..`、每 5 s 一条 `STATUS ... frames/crcErr/badType/badState/junk/ringDrop/notify/led/linkLost`。

## 3.1 PC 侧 BLE 外设服务（Nordic UART Service，2027-01-01 新增）

ESP32-S3 在连接 JDY-29（Central）的同时作为 **Peripheral / GATT Server** 广播，设备名 `HumanLamp-RX`（NimBLE 多连接链路，二者并行互不干扰）：

| 角色 | 特征 UUID | 属性 | 行为 |
|---|---|---|---|
| Service | `6E400001-B5A3-F393-E0A9-E50E24DCCA9E` | — | Nordic UART Service |
| RX（PC → ESP32） | `6E400002-B5A3-F393-E0A9-E50E24DCCA9E` | Write / WriteNoResponse，开放写 | 按 `\n`/`\r\n` 分行解析 ASCII 命令 |
| TX（ESP32 → PC） | `6E400003-B5A3-F393-E0A9-E50E24DCCA9E` | Notify | 转发每个有效雷达 `FRAME` 行、周期（5 s）与关键 `STATUS` 行及命令应答 |

命令：`PING\n` → 通知 `PONG\n`；`STATUS\n` → 通知当前 `STATUS ...\n` 行；其它 → `ERR unknown command\n`。
通知文本按对端 MTU-3 分片（NimBLE 不分片；PC 侧需按行重组），实测 MTU 256。订阅 TX 后立即推送一条 `STATUS`；`FRAME` 行格式与串口完全一致（`FRAME seq=.. state=.. dist=..cm movE=.. staE=.. flags=0x..`），串口日志功能保持不变。

广播由固件自行管理：`setupPeripheral()` 启动，断开后 `peripheralTick()` 每 1 s 重试直到重新广播；PC 连接/断开/MTU/订阅事件会打印 `PC BLE: ...` 串口日志。

PC 端 bleak 实测脚本：`host/ble_verify_rx.py`（扫描 → 连接 → 订阅 → PING/PONG → STATUS → ≥1 FRAME；`--serial COM6` 同时抓串口日志）：

```bash
python host/ble_verify_rx.py --serial COM6 --log docs/logs/rx_receiver_ble_peripheral_20270101.txt
```

2027-01-01 20:51 实测：广播名 `HumanLamp-RX`，服务/特征齐全，MTU 256；收到 `PONG`、`STATUS up=13382ms connected=1 notify=56 frames=51 crcErr=0 ...` 与连续 `FRAME seq=147..153` 通知，同时 COM6 串口 JDY-29 接收链路照常（日志 `docs/logs/rx_receiver_ble_peripheral_20270101.txt`）。

## 4. 编译与烧录

环境：`arduino-cli`、ESP32 Arduino core **4.0.0**，配置 `D:/Apps/Arduino15/arduino-cli.yaml`。
构建选项：FQBN `esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,UploadMode=default`（UART0 输出，`Serial` 走 CH343 → COM6；**不要用 `USBMode=hwcdc`**）。临时目录设到 `C:/Users/123/.cache/arduino_tmp`，构建目录 `C:/Users/123/.cache/arduino_build/rx_receiver`。

### 4.1 编译（仅板载 WS2812 GPIO48；外接 LED 已取消）

```powershell
$env:TEMP = "C:/Users/123/.cache/arduino_tmp"
$env:TMP  = "C:/Users/123/.cache/arduino_tmp"
& "C:/Users/123/.local/bin/arduino-cli.exe" --config-file "D:/Apps/Arduino15/arduino-cli.yaml" compile `
  --fqbn "esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,UploadMode=default" `
  --build-path "C:/Users/123/.cache/arduino_build/rx_receiver" `
  --warnings all "F:/人体感应小灯/firmware/rx_esp32s3/rx_receiver"
```

此构建已固定驱动板载 WS2812，无需额外宏。

本次编译结果（err 0，warnings 0，`--warnings all`）：
- 当前构建：**Flash 633908 B（48%）**，**RAM 28832 B（8%）**；2027-01-01 19:35 已烧录 COM6，banner 确认 `HOLD=1000ms`（日志 `docs/logs/rx_receiver_onboard_1000ms_20270101.txt`）
- BLE 外设版（2027-01-01 20:30，`--build-path C:/Users/123/.cache/arduino_build/rx_receiver_ble`）：**Flash 679932 B（51%）**，**RAM 29184 B（8%）**；已烧录 COM6 并通过 PC bleak 实测（见 3.1）。

### 4.2 烧录到 COM6（2027-01-01 已实测上传板载 RGB 构建成功）

```powershell
$env:TEMP = "C:/Users/123/.cache/arduino_tmp"
$env:TMP  = "C:/Users/123/.cache/arduino_tmp"
& "C:/Users/123/.local/bin/arduino-cli.exe" --config-file "D:/Apps/Arduino15/arduino-cli.yaml" upload `
  -p COM6 `
  --fqbn "esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,UploadMode=default" `
  --build-path "C:/Users/123/.cache/arduino_build/rx_receiver" `
  "F:/人体感应小灯/firmware/rx_esp32s3/rx_receiver"
```

注意事项：
- 烧录/串口监视器二选一，先关闭占用 COM6 的串口监视器（115200 8N1）；线插板上 **COM** 口（CH343，VID:PID `1A86:55D3`），不是 USB-OTG 口。
- 需要先编译（4.1）生成 `--build-path` 下二进制，再执行 4.2。
- 若上传卡住/找不到 COM6：检查 CH343 驱动与端口号，按住 BOOT 再短按 RST 进下载模式；供电不足也会导致连接异常。
- 灯效为板载 WS2812（GPIO48，内置），无需外接 LED。
- 调试时可同时观察 COM6 的 `CONNECT`/`FRAME`/`STATUS` 日志；若 COM6 被 RadarScope 等串口程序占用，先关闭它们再烧录。
- 实机结果（2027-01-01 11:59 板载 WS2812）：连接 JDY-29（RSSI -40 dBm），30 帧，crcErr=0，state=2/3，`led=1`；`STATUS` 格式见 `docs/logs/rx_receiver_onboard_20270101.txt`。
- 烧录本固件后 GPIO17/18 不再做 UART 桥；不要同时运行 `jdy_bridge.ino` / `radar_bridge.ino`。

## 5. 断线重连与 JDY-29 休眠限制

- **自动重连**：连接期间主循环每约 5 ms 轮询 `BLEClient::isConnected()`；检测到 BLE 断开后立即清空环形缓冲/半帧、置 `g_connected=false`，随后重新扫描（6 s 主动扫描，匹配地址或名称）、`connect(8000 ms)`、`discoverServices()`、匹配 FFE0/FFE1、订阅 Notify（等待 600 ms CCCD 生效）。任一步失败（扫描不到/连接失败/服务缺失/订阅失败）会 1 s 后重试，循环往复；LED 状态机不受重连阻塞影响。
- **JDY-29 空闲休眠/停止广播（实测已知风险）**：JDY-29 长时间空闲后曾出现 AT 不回复且**不广播**，断电重上电（VCC=5V）后恢复。若模块进入该状态，接收端扫描不到它，只能持续重试；本固件**无法远程唤醒**（完整 JDY-29 手册缺失，EN/唤醒方式未验证），需要给发射端 JDY-29 断电重启（或确认发射端 5V 供电/心跳持续发送）。
- **GATT 仍连接但无数据**：如果 JDY-29 没有断开 BLE 但发射端停止发帧/模块休眠，接收端会按 2 s 超时进入失联 2 Hz 闪烁并每 5 s 打印 `STATUS ... linkLost=1`，但**不会主动断开重连**（因为 `isConnected()` 仍为真）；恢复发帧后自动退出闪烁。这是当前协议/需求下的预期行为，也是“失联”与“无人”的区分方式。
- 发射端必须在工作窗口内持续 10 Hz 发送（含 State=0 心跳），否则接收端会判定失联并闪烁。
- 接收端与发射端电源相互独立；发射端需保证 JDY-29 的 5V 供电稳定（载板 3.6–6V，3.3V 不启动）。

## 6. 主机端逻辑验证（可选）

`rx_protocol.h` 是纯 C 逻辑（无 Arduino 依赖），可移植到主机测试。本次环境无 gcc，使用 Python 按同等算法做了主机仿真：
- CRC8 对照 `tools/protocol.py` 与 `ble_gatt_test.ino` 实测的 4 条 11 字节帧（`A5 5A 01 01 03 B9 00 40 3B 01 E2` 等）全部一致；
- 200 组随机字节流（合法帧/坏 CRC/坏 Type/坏 State/垃圾字节/随机分片/半帧）解析结果与 `tools/protocol.py::parse_wire_frames` 完全一致；
- 假帧头/坏帧后的滑动窗口重同步、LED 保持 1000 ms、State=0 不刷新保持、2000 ms 失联优先级、2 Hz（250/250 ms）闪烁、恢复退出、`millis()` 32 位环绕等场景全部通过。
