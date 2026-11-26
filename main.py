"""ARC — Premium Desktop Music Player entry point."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure package-relative imports resolve cleanly regardless of launch cwd
ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config import configure_qt_environment, ensure_directories

configure_qt_environment()

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication

from config import APP_NAME, APP_VERSION, FONTS_DIR, UI_FONT_FAMILY
from ui.icons import ensure_brand_assets
from ui.main_window import ArcMainWindow, build_global_stylesheet


def _load_custom_fonts() -> None:
    if not FONTS_DIR.exists():
        return
    for font_file in FONTS_DIR.iterdir():
        if font_file.suffix.lower() in (".ttf", ".otf"):
            QFontDatabase.addApplicationFont(str(font_file))


def main() -> int:
    ensure_directories()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("ARC Audio")

    ensure_brand_assets()
    _load_custom_fonts()
    app.setFont(QFont(UI_FONT_FAMILY, 10))
    app.setStyleSheet(build_global_stylesheet())

    window = ArcMainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
