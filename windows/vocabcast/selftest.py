"""Real acceptance checks usable inside the frozen Windows executable.

No tests package, developer tools, FFmpeg executable or external Python is needed.
Real model weights must already have been installed with explicit consent.
"""

from __future__ import annotations

import json
import os
import platform
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .config import ASSETS, FSRS_VERSION, Paths
from .domain import LEVELS, qualifies
from .exporting import export_anki
from .models import ModelManager
from .pipeline import Pipeline
from .storage import Store


def run(report_path: Path | None, models_dir: Path | None):
    started = time.monotonic()
    report = {
        "application": __version__,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "at_utc": datetime.now(timezone.utc).isoformat(),
        "fsrs": FSRS_VERSION,
        "checks": [],
        "media": [],
        "passed": False,
    }

    def require(condition, name):
        if not condition:
            raise AssertionError(name)
        report["checks"].append(name)

    try:
        models = ModelManager(models_dir or Paths.default().models)
        require(models.ready("whisper-tiny"), "Real, SHA-256-verified local speech model installed")
        require(models.ready("translate-en-fa"), "Real, SHA-256-verified local translation model installed")
        if models.ready("translate-hplt"):
            from .translation import LocalTranslator
            from .lexical_evidence import persian_key

            translator = LocalTranslator(models.path("translate-hplt"), 2, hplt=True)
            translated = translator.translate("Inflation erodes the purchasing power of money.")
            require(persian_key("قدرت خرید") in persian_key(translated),
                    "Bundled runtime converts and runs the real HPLT English–Persian model")
            del translator
        if platform.system() == "Linux" and not os.environ.get("DISPLAY"):
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QEventLoop, Qt, QTimer
        from PySide6.QtGui import QFont, QFontDatabase
        from PySide6.QtWidgets import QApplication
        from .ui import MainWindow

        app = QApplication.instance() or QApplication([])
        app.setStyle("Fusion")
        app.setLayoutDirection(Qt.RightToLeft)
        QFontDatabase.addApplicationFont(str(ASSETS / "Vazirmatn-Regular.ttf"))
        app.setFont(QFont("Vazirmatn", 10))
        app.setStyleSheet((ASSETS / "theme.qss").read_text(encoding="utf8"))
        with tempfile.TemporaryDirectory(prefix="vocabcast-acceptance-") as temporary:
            root = Path(temporary)
            pipeline = Pipeline(Paths(root / "داده‌های-آزمایش"))
            pipeline.models = models
            window = MainWindow(pipeline, interactive=False)
            window.show()
            app.processEvents()
            require(window.layoutDirection() == Qt.RightToLeft, "Persian RTL desktop window rendered")
            require(
                [x for x in LEVELS if qualifies(x, "B1", False)] == ["B1", "B2", "C1", "C2"],
                "B1 lower bound includes B1/B2/C1/C2",
            )
            for index, extension in enumerate(("wav", "mp3", "mp4", "mkv")):
                path = ASSETS / "smoke" / ("jfk." + extension)
                jid = pipeline.store.new_job(
                    "JFK — " + extension, {"kind": "file", "path": str(path)}, "B1", True
                )
                before = len(pipeline.store.decks())
                pipeline.prepare(jid)
                segments = pipeline.store.segments(jid)
                transcript = " ".join(s.text for s in segments)
                require(
                    "country" in transcript.lower(), f"Real {extension.upper()} speech transcribed locally"
                )
                require(
                    all(s.start is not None for s in segments),
                    f"{extension.upper()} ASR timestamps preserved",
                )
                require(
                    len(pipeline.store.decks()) == before,
                    f"{extension.upper()} preview creates no cards before confirmation",
                )
                candidates = pipeline.store.candidates(jid)
                require(bool(candidates), f"{extension.upper()} real vocabulary candidates extracted")
                require(
                    len({c.key for c in candidates}) == len(candidates),
                    f"{extension.upper()} candidates deduplicated by item and sense",
                )
                for c in candidates:
                    c.selected = bool(c.definition and c.extra.get("dictionary_example"))
                pipeline.store.save_candidates(jid, candidates)
                if index == 0:
                    window.load_preview(jid)
                    require(
                        window.candidate_model.rowCount() == len(candidates),
                        "Complete virtualized preview displayed",
                    )
                    ticks = [0]
                    review_seen = [False, False]
                    loop = QEventLoop()

                    def advance_graphical_review():
                        from .draft_review import DraftReviewDialog

                        ticks[0] += 1
                        dialog = app.activeModalWidget()
                        if isinstance(dialog, DraftReviewDialog):
                            review_seen[0] = True
                            review_seen[1] = not pipeline.store.decks()
                            dialog.acknowledge.setChecked(True)
                            dialog.save_button.click()
                        job = pipeline.store.job(jid)
                        if job["state"] in ("completed", "failed", "cancelled"):
                            loop.quit()

                    timer = QTimer()
                    timer.setInterval(20)
                    timer.timeout.connect(advance_graphical_review)
                    timer.start()
                    window.confirm_generate()  # The exact graphical confirmation action used in production.
                    timeout = QTimer()
                    timeout.setSingleShot(True)
                    timeout.timeout.connect(loop.quit)
                    timeout.start(600000)
                    loop.exec()
                    timer.stop()
                    timeout.stop()
                    app.processEvents()
                    require(not window.task.isRunning(), "Background card generation completed")
                    require(ticks[0] > 2, "GUI event loop stayed responsive during real inference")
                    require(review_seen[0], "Graphical bilingual draft review displayed")
                    require(review_seen[1], "Generated drafts do not become a deck before translation review")
                    require(
                        pipeline.store.job(jid)["state"] == "completed",
                        "Graphical Generate Flashcards confirmation succeeded",
                    )
                    did = pipeline.store.decks()[0]["id"]
                else:
                    pipeline.confirm(jid, candidates, "JFK — " + extension)
                    did = pipeline.generate(jid)["deck_id"]
                cards = pipeline.store.library(deck_id=did)
                require(bool(cards), f"{extension.upper()} bilingual flashcards generated")
                for row in cards:
                    content = row["content"]
                    require(
                        bool(content["persian"] and content["source_translation"]),
                        f"{extension.upper()}: {content['item']} has Persian meaning and contextual translation",
                    )
                    require(
                        content["source_sentence"] in transcript,
                        f"{extension.upper()}: {content['item']} preserves actual source excerpt",
                    )
                report["media"].append(
                    {
                        "container": extension,
                        "transcript": transcript,
                        "candidates": len(candidates),
                        "cards": len(cards),
                    }
                )
                require(path.is_file(), f"{extension.upper()} original input was not deleted")
                require(
                    pipeline.store.segments(jid) == [],
                    f"{extension.upper()} full temporary transcript purged after generation",
                )
            row = pipeline.store.library()[0]
            updated = pipeline.store.rate(row["id"], 3, row["version"])
            reopened = Store(pipeline.paths.db)
            require(reopened.stats()["total"] > 0, "Cards survive database close and reopen")
            require(
                next(x for x in reopened.library() if x["id"] == row["id"])["due"] == updated.due.isoformat(),
                "FSRS state survives reopen",
            )
            category = reopened.add_category("آموزش زبان")
            did = reopened.decks()[0]["id"]
            reopened.edit_deck(did, "سخنرانی — عنوان جدید", category)
            require(
                reopened.decks()[0]["category"] == "آموزش زبان",
                "Persian deck rename and categorization persisted",
            )
            exported = root / "anki.tsv"
            count = export_anki(reopened, exported, did)
            require(
                count > 0 and "#separator:tab" in exported.read_text(encoding="utf8"),
                "Anki UTF-8 TSV exported with explicit field mapping",
            )
            backup = root / "backup.sqlite3"
            reopened.backup(backup)
            restored = Store(root / "restored.sqlite3")
            restored.restore(backup)
            require(restored.stats() == reopened.stats(), "Online SQLite backup restored with learning state")
            reopened.set_known(row["id"], True)
            require(
                all(r["id"] != row["id"] for r in reopened.library(due_only=True)),
                "Known words removed from due queue",
            )
            require(not list(pipeline.paths.temp.iterdir()), "All owned temporary media cleaned")
            window.close()
            app.processEvents()
            report["passed"] = True
    except BaseException:
        report["error"] = traceback.format_exc()
    report["elapsed_seconds"] = round(time.monotonic() - started, 2)
    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    if sys.stdout:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1
