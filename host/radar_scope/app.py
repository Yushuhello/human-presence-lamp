#!/usr/bin/env python
"""RadarScope 启动入口：python host/radar_scope/app.py [--demo]。"""

from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))


def _install_excepthook() -> None:
    """捕获未处理异常并打印堆栈，不静默吞掉。"""

    def _hook(exc_type, exc_value, exc_tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        print(f"[RadarScope] 未处理异常:\n{text}", file=sys.stderr, end="", flush=True)

    sys.excepthook = _hook


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RadarScope · LD2410C 雷达上位机")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="启动后自动运行演示数据源（无参数时也为默认行为）",
    )
    parser.parse_args(argv)

    _install_excepthook()

    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QApplication

    # 必须在 QApplication 创建之前设置高 DPI 属性
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv[:1])
    app.setApplicationName("RadarScope")
    app.setApplicationDisplayName("RadarScope")
    app.setOrganizationName("RadarScope")

    from radar_scope.main_window import MainWindow
    from radar_scope.theme import get_theme_manager, ui_font

    app.setFont(ui_font(10))
    theme_manager = get_theme_manager()
    if not theme_manager.applied:
        theme_manager.apply()

    # --demo 与无参数均默认启动演示数据源；MainWindow 还支持 auto_start=False 供测试
    window = MainWindow(auto_start=True)
    window.show()
    return int(app.exec_())


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
