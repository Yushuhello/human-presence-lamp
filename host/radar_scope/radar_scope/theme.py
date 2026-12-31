"""RadarScope 主题系统。

提供深/浅两套调色板、ThemeManager（qfluentwidgets 主题 + QSettings 持久化 +
palette_changed 信号）以及界面层共用的小工具（字体 / 颜色混合）。
"""

from __future__ import annotations

from PyQt5.QtCore import QObject, QSettings, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPalette
from PyQt5.QtWidgets import QApplication
from qfluentwidgets import Theme, setTheme

SETTINGS_ORG = "RadarScope"
SETTINGS_APP = "RadarScope"
SETTINGS_THEME_KEY = "theme"

DEFAULT_THEME = "dark"

# 字体族：界面用微软雅黑/Segoe UI，数值与 hex 用 Cascadia Mono/Consolas
UI_FONT_FAMILIES = ["Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei"]
MONO_FONT_FAMILIES = ["Cascadia Mono", "Consolas", "Courier New"]

# 深色主题
DARK_PALETTE: dict[str, str] = {
    "bg": "#0B1220",
    "card": "#111A2E",
    "card_alt": "#0E1729",
    "card_border": "#1E2B45",
    "border": "#24324F",
    "text": "#E6EDF7",
    "text_muted": "#9FB0C9",
    "text_subtle": "#6F819B",
    "track": "#1C2940",
    "grid": "#22314D",
    "moving": "#22D3EE",
    "static": "#A78BFA",
    "detect": "#F59E0B",
    "ok": "#34D399",
    "error": "#F87171",
    "accent": "#22D3EE",
    "accent_alt": "#A78BFA",
    "pill_bg": "#16233A",
    "selection": "#1B3A56",
    "plot_bg": "#111A2E",
}

# 浅色主题
LIGHT_PALETTE: dict[str, str] = {
    "bg": "#F5F7FB",
    "card": "#FFFFFF",
    "card_alt": "#F8FAFD",
    "card_border": "#E3E8F2",
    "border": "#DCE3EF",
    "text": "#0F172A",
    "text_muted": "#51607A",
    "text_subtle": "#7C8BA3",
    "track": "#E7ECF5",
    "grid": "#E2E8F2",
    "moving": "#0891B2",
    "static": "#7C3AED",
    "detect": "#D97706",
    "ok": "#34D399",
    "error": "#F87171",
    "accent": "#0891B2",
    "accent_alt": "#7C3AED",
    "pill_bg": "#EEF2F9",
    "selection": "#DCEBFA",
    "plot_bg": "#FFFFFF",
}

PALETTES: dict[str, dict[str, str]] = {
    "dark": DARK_PALETTE,
    "light": LIGHT_PALETTE,
}


def normalize_theme_name(theme) -> str:
    """把 Theme 枚举 / 字符串规范化为 'dark' | 'light'。"""
    if isinstance(theme, Theme):
        return "light" if theme == Theme.LIGHT else "dark"
    name = str(theme).strip().lower()
    if name in ("light", "浅色", "亮色"):
        return "light"
    if name in ("dark", "深色", "暗色"):
        return "dark"
    raise ValueError(f"未知主题: {theme!r}")


def with_alpha(color, alpha: int) -> QColor:
    """返回带 alpha（0-255）的 QColor；不修改入参。"""
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def state_color(palette: dict, state: int) -> str:
    """状态码 -> palette 颜色键。无人=正常绿，运动=青，静止=紫，运动+静止=琥珀。"""
    if state == 1:
        return palette["moving"]
    if state == 2:
        return palette["static"]
    if state == 3:
        return palette["detect"]
    return palette["ok"]


def ui_font(size_px: int = 12, weight: int = QFont.Normal) -> QFont:
    font = QFont()
    font.setFamilies(UI_FONT_FAMILIES)
    font.setPixelSize(int(size_px))
    font.setWeight(weight)
    return font


def mono_font(size_px: int = 12, weight: int = QFont.Normal) -> QFont:
    font = QFont()
    font.setFamilies(MONO_FONT_FAMILIES)
    font.setPixelSize(int(size_px))
    font.setWeight(weight)
    return font


class ThemeManager(QObject):
    """管理 RadarScope 深/浅主题：qfluentwidgets 控件 + 自绘控件调色板。"""

    palette_changed = pyqtSignal(dict)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        saved = self._settings.value(SETTINGS_THEME_KEY, DEFAULT_THEME)
        try:
            name = normalize_theme_name(saved or DEFAULT_THEME)
        except ValueError:
            name = DEFAULT_THEME
        self._theme_name = name
        self._palette = dict(PALETTES[name])
        self._applied = False

    @property
    def theme_name(self) -> str:
        return self._theme_name

    @property
    def is_dark(self) -> bool:
        return self._theme_name == "dark"

    @property
    def palette(self) -> dict[str, str]:
        return dict(self._palette)

    @property
    def applied(self) -> bool:
        return self._applied

    def setTheme(self, theme) -> None:
        """切换并持久化主题；theme 可为 'dark'/'light' 或 Theme 枚举。"""
        name = normalize_theme_name(theme)
        self._theme_name = name
        self._palette = dict(PALETTES[name])
        self._settings.setValue(SETTINGS_THEME_KEY, name)
        self._settings.sync()
        self.apply()

    def set_theme(self, theme) -> None:
        self.setTheme(theme)

    def toggle(self) -> str:
        """在深/浅之间切换，返回切换后的主题名。"""
        self.setTheme("light" if self.is_dark else "dark")
        return self._theme_name

    def apply(self) -> None:
        """把当前主题应用到 qfluentwidgets、QApplication 调色板，并广播 palette。"""
        theme = Theme.DARK if self.is_dark else Theme.LIGHT
        setTheme(theme, save=False)
        self._apply_app_palette()
        self._applied = True
        self.palette_changed.emit(dict(self._palette))

    def _apply_app_palette(self) -> None:
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return
        p = self._palette
        pal = QPalette()
        pal.setColor(QPalette.Window, QColor(p["bg"]))
        pal.setColor(QPalette.WindowText, QColor(p["text"]))
        pal.setColor(QPalette.Base, QColor(p["card"]))
        pal.setColor(QPalette.AlternateBase, QColor(p["card_alt"]))
        pal.setColor(QPalette.Text, QColor(p["text"]))
        pal.setColor(QPalette.Button, QColor(p["card"]))
        pal.setColor(QPalette.ButtonText, QColor(p["text"]))
        pal.setColor(QPalette.ToolTipBase, QColor(p["card"]))
        pal.setColor(QPalette.ToolTipText, QColor(p["text"]))
        pal.setColor(QPalette.Highlight, QColor(p["accent"]))
        pal.setColor(QPalette.HighlightedText, QColor("#08101F") if self.is_dark else QColor("#FFFFFF"))
        pal.setColor(QPalette.Disabled, QPalette.Text, QColor(p["text_subtle"]))
        pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(p["text_subtle"]))
        pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor(p["text_subtle"]))
        app.setPalette(pal)


_theme_manager: ThemeManager | None = None


def get_theme_manager() -> ThemeManager:
    """返回进程内共享的 ThemeManager（首次调用时创建并应用）. """
    global _theme_manager
    if _theme_manager is None:
        _theme_manager = ThemeManager()
        _theme_manager.apply()
    return _theme_manager


def set_theme_manager(manager: ThemeManager) -> ThemeManager:
    """注册共享 ThemeManager（供 app.py 启动时使用）。"""
    global _theme_manager
    _theme_manager = manager
    return manager
