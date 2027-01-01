# RadarScope · LD2410C 雷达上位机

面向本项目 LD2410C 24GHz 人体存在雷达的 **桌面测试上位机**（Python 3 + PyQt5 + PyQt-Fluent-Widgets + pyqtgraph）。用于 M2/M3 阶段直接读取雷达原始串口帧、可视化状态/距离/能量、录制与回放数据，以及模拟接收端 LED 行为。不连接发射端 STM32、不依赖 BLE，只做雷达数据侧的可视化与记录。

![RadarScope 演示模式（深色）](../../docs/images/radarscope-demo.png)

> 更详细的使用/接线/烧录/排障说明见 [`docs/05-雷达上位机使用说明.md`](../../docs/05-雷达上位机使用说明.md)；干净深/浅色 1440×900 截图：[`docs/images/radarscope-dark.png`](../../docs/images/radarscope-dark.png)、[`docs/images/radarscope-light.png`](../../docs/images/radarscope-light.png)。

## 功能

- **三种数据源**：串口直连（COM 口自动识别：`radar_bridge`/LD2410C 原始帧 256000 8N1，或 `rx_receiver` BLE 接收端调试日志 115200 8N1）、回放（CSV 录制文件或文本日志）、演示（内置 11 s 循环剧本，10 Hz）。
- **五个实时 KPI 卡**：当前状态（无人/运动/静止/运动+静止）、运动距离+能量、静止距离+能量、探测距离、链路帧率（总帧/坏帧）。
- **可视化**：距离曲线（运动/静止/探测，30 s/60 s/5 min 滚动窗）、能量曲线、自绘半圆雷达态势（0–600 cm 同心弧 + 目标光点 + 探测弧高亮）、探测范围空间可视化（运动/静止/探测距离在真实量程内的空间分布）。
- **链路健康**：帧率、总帧/有效/坏帧/resync、接收字节、最后帧时间；可选 **模拟灯效** 开关（有人立即亮并保持 1 s；无人 1 s 后灭；2 s 无合法帧则失联 2 Hz 闪烁）。
- **录制与回放**：任意来源录制为 CSV（10 列，含原始帧 hex）；回放支持播放/暂停、进度拖动、0.5×/1×/2×/4× 倍速、循环。
- **原始帧表**：最近 500 行（时间/状态/距离能量/探测距离/hex），自动滚动，点击或双击查看帧详情。
- **可选降噪开关（顶栏，默认关）**：距离 5 帧中值 + 能量 5 帧中值/E​​MA（α=0.35）+ 状态连续确认 3 帧；仅作用于看板显示，原始帧表与录制保留原始值；真实日志运动/静止距离抖动 -69%/-68%，运动能量 -76%，状态切换 20→6。
- **深/浅色主题**：右上角按钮一键切换（QSettings 持久化，默认深色），所有自绘控件与 pyqtgraph 即时刷新。
- **导出截图**：保存当前窗口 PNG 到 `recordings/screenshots/`。

## 安装

环境：Windows + Python 3.10+（本机已验证 **Python 3.14.6**），依赖见 [`requirements.txt`](./requirements.txt)：

```bash
python -m pip install -r host/radar_scope/requirements.txt
```

已安装/验证版本：`PyQt5 5.15.11`、`PyQt-Fluent-Widgets 1.11.2`、`pyqtgraph 0.14.0`、`pyserial 3.5`。

## 运行

在仓库根目录 `F:/人体感应小灯`：

```bash
python host/radar_scope/app.py --demo      # 演示模式（默认即演示模式，无需硬件）
python host/radar_scope/app.py             # 同上，默认启动演示
```

或双击/运行 [`scripts/run_radar_host.bat`](./scripts/run_radar_host.bat)。

**串口直连模式**：需要先把 `firmware/rx_esp32s3/radar_bridge/radar_bridge.ino` 烧录到 ESP32-S3（COM 口 CH343 = COM6），按 [`docs/03-接线说明.md`](../../docs/03-接线说明.md) §2.3 接好 LD2410C，然后在界面顶部选 **串口直连** → 端口 `COM6`、波特率 `256000` → 点击 **连接**。演示模式下无需任何硬件。

## 界面操作速查

| 位置 | 操作 |
|---|---|
| 顶部数据源 `串口直连 / 回放 / 演示` | 切换数据源；演示自动开始，串口需点「连接」，回放需先选文件或已加载 |
| 顶部右侧状态药丸 | 显示未连接 / 串口 Hz / 回放中倍速 / 演示 Hz |
| 顶部右侧太阳/月亮按钮 | 一键切换深色/浅色主题（持久化） |
| 顶部右侧「降噪」开关 | 默认关；开启后看板显示经距离中值/能量 EMA/状态去抖；帧表与录制仍为原始值（详见 docs/05 第 7 节） |
| 端口 + 刷新 / 波特率 / 连接 | 串口模式下选择端口（默认 COM6）与波特率（默认 256000）并连接/断开；重连前可点刷新 |
| 开始录制/停止录制 | 录制任何来源的有效帧到 CSV，停止后在右下角提示路径与帧数 |
| 打开回放 | 选择 `.csv` / `.txt` / `.log`（录制 CSV 或 `docs/logs/` 的文本日志）并播放 |
| 回放条 | 播放/暂停、进度条（松手跳转清空缓冲）、0.5×/1×/2×/4×、循环 |
| 清空日志 / 自动滚动 | 清空帧表 / 切换最新帧是否自动置底 |
| 导出截图 | 保存窗口 PNG 到 `recordings/screenshots/` |
| 模拟灯效 | 按当前帧时间模拟 LED 规则并显示模拟灯状态 |
| 原始帧表某行 | 单击/双击弹出帧详情（解码字段 + 等宽 hex + 时间） |

## 录制文件格式

- 目录：`host/radar_scope/recordings/`（已加入 `.gitignore`，不入库；截图在 `recordings/screenshots/`）。
- 文件名：`radar_YYYYMMDD_HHMMSS.csv`。
- 列：`timestamp_ms,iso_time,state,state_name,moving_cm,moving_energy,static_cm,static_energy,detect_cm,raw_hex`。
- 文本日志回放：支持 `docs/logs/ld2410_test_20261231.txt` 中的 `raw(...): F4 F3 ...` 行（按 10 Hz 合成相对时间）。当前该日志可解析出 **123 条**完整帧。

## 目录结构

```
host/radar_scope/
├── app.py                      # 入口（高 DPI、主题加载、--demo）
├── requirements.txt
├── README.md
├── scripts/run_radar_host.bat
├── radar_scope/
│   ├── __init__.py
│   ├── models.py               # Sample / StreamStats / 状态名
│   ├── sources.py              # Ld2410StreamParser / SerialSource / ReplaySource / DemoSource
│   ├── recorder.py             # Recorder / load_csv / import_text_log
│   ├── filters.py              # SampleFilter / FilterConfig（距离中值 + 能量 EMA + 状态去抖）
│   ├── theme.py                # 深/浅 palette + ThemeManager + QSettings
│   ├── main_window.py          # 单页仪表盘、信号/切源/录制/回放逻辑
│   └── widgets/
│       ├── stat_cards.py       # 5 KPI 卡、状态药丸、健康卡+模拟灯效
│       ├── charts.py           # 距离/能量 pyqtgraph 曲线
│       ├── proximity_view.py   # 半圆雷达态势自绘
│       ├── range_space_view.py # 探测范围空间可视化
│       ├── frame_table.py      # 500 行原始帧表 + 详情弹窗
│       └── playback_bar.py     # 工具条/回放条
├── tests/                      # unittest（协议扫描/录制/演示回放/降噪/范围空间集成）
└── recordings/                 # 运行时生成（git 忽略）
```

## 测试

```bash
python tools/protocol.py                                  # all self-tests passed
QT_QPA_PLATFORM=offscreen python -m unittest discover -s host/radar_scope/tests -v  # 全部通过
```

## 已知限制 / 排障

- **串口打开失败/无数据**：确认已烧录 `radar_bridge.ino`（COM6，UART0 输出构建 `USBMode=default,CDCOnBoot=default,UploadMode=default`）；确认 LD2410C GPIO17/18 接线（GPIO18←雷达 TX、GPIO17→雷达 RX）、雷达 VCC=5V 且已拔掉 JDY 信号线；确认没有其他程序占用 COM6。
- **看到 `Access is denied`/编译失败（Arduino CLI）**：本机曾遇系统临时目录权限问题，设置 `TEMP`/`TMP` 到可写目录并用 `--build-path`。
- 文本日志/录制回放只做数据重放，不重新解析坏帧；坏帧统计来自实时串口解析（回放样本有效帧计数来自文件行数）。
- 真机已验证环境：ESP32-S3 HW-678A/B + CH343 COM6 + LD2410C（COM6 256000 8N1），详见 `docs/logs/radar_host_serial_20260101.txt`。
