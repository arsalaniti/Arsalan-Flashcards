"""Exercise the packaged interface and capture its actual Windows-client views."""
from __future__ import annotations

import json
import tempfile
import traceback
from pathlib import Path

from .config import Paths
from .pipeline import Pipeline


def run(target: Path):
    from PySide6.QtCore import QEventLoop, Qt, QTimer
    from PySide6.QtWidgets import QApplication, QPushButton

    from .app import configure_application
    from .localization import set_language
    from .ui import MainWindow

    target.mkdir(parents=True, exist_ok=True)
    report = {"passed": False, "checks": []}
    app = QApplication.instance() or QApplication([])
    configure_application(app)

    def check(value, name):
        if not value:
            raise AssertionError(name)
        report["checks"].append(name)

    try:
        with tempfile.TemporaryDirectory(prefix="vocabcast-desktop-smoke-") as temp:
            root = Path(temp)
            pipeline = Pipeline(Paths(root / "data"))
            window = MainWindow(pipeline, interactive=False)
            window.show()

            def shot(name):
                app.processEvents()
                if not window.grab().save(str(target / (name + ".png"))):
                    raise OSError("Could not capture " + name)

            def wait_for_task():
                if not window.task.isRunning():
                    app.processEvents()
                    return
                loop = QEventLoop()
                window.task.finished.connect(loop.quit)
                QTimer.singleShot(60000, loop.quit)
                loop.exec()
                app.processEvents()
                if window.task.isRunning():
                    window.task.cancel_event.set()
                    window.task.wait()
                    raise TimeoutError("Desktop task did not finish")

            check(window.layoutDirection() == Qt.RightToLeft, "Persian desktop opens in RTL")
            labels = {button.text() for button in window.findChildren(QPushButton)}
            check({"لینک آنلاین", "فایل ویدیو", "فایل صوتی"} <= labels and window.import_drop.acceptDrops(),
                  "Three separate sources and shared drop zone")
            shot("01-home")
            transcript = root / "reference.txt"
            transcript.write_text(
                "We need to carry out the experiment. More evidence may guide the research. "
                "The change was significant. Comprehension improves with consistent effort. "
                "It is unhelpful to ignore the evidence. They opened a bank account to deposit money.",
                encoding="utf8",
            )
            window.create_job({"kind": "transcript", "path": str(transcript)}, "Learning How to Learn")
            wait_for_task()
            check(window.stack.currentIndex() == 1 and window.generate_button.isEnabled(),
                  "Background transcript import reaches the vocabulary preview")
            rows = window.candidate_model.rows
            check(bool(rows) and all(c.selected for c in rows), "All qualifying CEFR candidates selected")
            check(not pipeline.store.decks(), "Confirmation is required before cards are stored")
            shot("02-preview")
            window.generate_button.click()
            wait_for_task()
            deck = pipeline.store.decks()[0]
            payload = pipeline.store.library(deck_id=deck["id"])
            check(len(payload) == len(rows), "All selected items persist in one source deck")
            shot("03-library")
            from .exporting import export_package

            check(export_package(pipeline.store, target / "smoke-deck.apkg", deck["id"]) == len(rows),
                  "Anki package exports the selected deck")
            window.show_page(3)
            check(window.current_card and window.review_answer.isHidden(), "Review opens with a hidden answer")
            shot("04-review")
            window.reveal()
            check(window.review_answer.text() and not window.review_answer.isHidden(), "Quick Persian answer reveals")
            shot("05-answer")
            window.show_page(4)
            shot("06-settings")
            window.font_size.setValue(120)
            window.language_combo.setCurrentIndex(window.language_combo.findData("en"))
            check(window.layoutDirection() == Qt.LeftToRight and window.heading.text() == "Settings",
                  "Language switches to English without restarting")
            check(window.font_size.value() == 120 and pipeline.store.get_setting("font_scale") == 120,
                  "Font scale and language are persisted")
            shot("07-settings-en")
            window.close()
            set_language("fa")
        report["passed"] = True
    except Exception:
        report["error"] = traceback.format_exc()
    (target / "desktop-smoke.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    return 0 if report["passed"] else 1
