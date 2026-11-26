from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import ASSETS, Paths


def configure_application(app):
    from PySide6.QtGui import QFont, QFontDatabase, QIcon

    app.setApplicationName("VocabCast")
    app.setOrganizationName("VocabCast")
    if (ASSETS / "Vazirmatn-Regular.ttf").exists():
        QFontDatabase.addApplicationFont(str(ASSETS / "Vazirmatn-Regular.ttf"))
        app.setFont(QFont("Vazirmatn", 10))
    if (ASSETS / "icon.png").exists():
        app.setWindowIcon(QIcon(str(ASSETS / "icon.png")))
    app.setStyle("Fusion")


def main(argv=None):
    parser = argparse.ArgumentParser(description="VocabCast desktop")
    parser.add_argument(
        "--self-test", action="store_true", help="Run packaged acceptance checks; creates only temporary data"
    )
    parser.add_argument("--report", type=Path)
    parser.add_argument("--desktop-smoke", type=Path, metavar="OUTPUT_DIR",
                        help="Test the bundled desktop with temporary data and capture screens")
    parser.add_argument("--models-dir", type=Path)
    parser.add_argument("--provision-models", action="store_true", help="For automated build validation only")
    parser.add_argument("--accept-model-downloads", action="store_true")
    args = parser.parse_args(argv)
    if args.provision_models:
        from .models import ModelManager

        manager = ModelManager(args.models_dir or Paths.default().models)
        for key in ("whisper-tiny", "translate-en-fa", "translate-hplt"):
            manager.install(key, consent=args.accept_model_downloads)
        return 0
    if args.desktop_smoke:
        from .desktop_smoke import run

        return run(args.desktop_smoke)
    if args.self_test:
        from .selftest import run

        return run(args.report, args.models_dir)
    paths = Paths.default()
    paths.ensure()
    handler = RotatingFileHandler(
        paths.root / "diagnostics.log", maxBytes=1024**2, backupCount=2, encoding="utf8"
    )
    logging.basicConfig(
        level=logging.WARNING, handlers=[handler], format="%(asctime)s %(levelname)s %(message)s"
    )
    from PySide6.QtCore import QLockFile, QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    from .pipeline import Pipeline
    from .ui import MainWindow

    app = QApplication(sys.argv[:1])
    configure_application(app)
    lock = QLockFile(str(paths.root / "instance.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, "VocabCast", "برنامه از قبل باز است. همان پنجره را باز کن.")
        return 0
    try:
        pipeline = Pipeline(paths)
        pipeline.cleanup_temporary()
        pipeline.store.recover_jobs()
        if pipeline.store.stats()["total"]:
            target = paths.backups / ("automatic-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".sqlite3")
            pipeline.store.backup(target)
            for old in sorted(paths.backups.glob("automatic-*.sqlite3"))[:-7]:
                old.unlink(missing_ok=True)
        window = MainWindow(pipeline)
        window.show()
        QTimer.singleShot(0, window.first_run)
        return app.exec()
    except Exception as exc:
        from .domain import UserError

        logging.exception("Startup failed")
        message = (
            str(exc)
            if isinstance(exc, UserError)
            else "برنامه شروع نشد؛ فضای دیسک و فایل پشتیبان را بررسی کن. گزارش فنی در پوشهٔ دادهٔ برنامه ذخیره شد."
        )
        QMessageBox.critical(None, "VocabCast", message)
        return 1
    finally:
        lock.unlock()


if __name__ == "__main__":
    raise SystemExit(main())
