from __future__ import annotations

import logging
import os
import sys
from pathlib import Path


APP_NAME = "OASIS PDF"


def _bundle_root() -> Path:
    return Path(__file__).resolve().parent


def _internal_root() -> Path:
    return _bundle_root() / "_internal"


def _configure_paths() -> None:
    root = _bundle_root()
    internal = _internal_root()
    pyside = internal / "PySide6"

    os.chdir(root)
    if str(internal) not in sys.path:
        sys.path.insert(0, str(internal))

    os.environ["PATH"] = os.pathsep.join(
        [
            str(internal),
            str(pyside),
            str(internal / "pywin32_system32"),
            os.environ.get("PATH", ""),
        ]
    )

    if os.name == "nt" and hasattr(os, "add_dll_directory"):
        for path in (internal, pyside, internal / "pywin32_system32"):
            if path.exists():
                os.add_dll_directory(str(path))

    os.environ.setdefault("QT_PLUGIN_PATH", str(pyside / "plugins"))
    os.environ.setdefault("QML2_IMPORT_PATH", str(pyside / "qml"))
    os.environ.setdefault(
        "QTWEBENGINEPROCESS_PATH", str(pyside / "QtWebEngineProcess.exe")
    )
    os.environ.setdefault("QTWEBENGINE_RESOURCES_PATH", str(pyside / "resources"))
    os.environ.setdefault("QTWEBENGINE_LOCALES_PATH", str(pyside / "translations"))


def _configure_logging() -> None:
    log_dir = _internal_root() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "oasis_pdf.log"

    root_logger = logging.getLogger()
    if root_logger.handlers:
        return

    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)

    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(file_handler)
    root_logger.addHandler(stream_handler)


def main() -> int:
    _configure_paths()
    _configure_logging()

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication
    import config
    from ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(config.APP_ORG)

    icon_candidates = [
        _bundle_root() / "logo.ico",
        _bundle_root() / "Logo.ico",
        _bundle_root() / "logo.png",
        _bundle_root() / "Logo.png",
    ]
    for icon_path in icon_candidates:
        if icon_path.exists():
            app.setWindowIcon(QIcon(str(icon_path)))
            break

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
