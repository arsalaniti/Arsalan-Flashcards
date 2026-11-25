"""Real local inference on a 330-second loop of the JFK speech; no mocked ASR."""

import argparse
import json
import tempfile
import threading
import time
from pathlib import Path

from vocabcast.config import Paths
from vocabcast.domain import Cancelled
from vocabcast.models import ModelManager
from vocabcast.pipeline import Pipeline

parser = argparse.ArgumentParser()
parser.add_argument("--models-dir", type=Path, required=True)
parser.add_argument("--report", type=Path, required=True)
args = parser.parse_args()
start = time.monotonic()
report = {"fixture": "330-second repeated real JFK speech, locally re-encoded MP3", "passed": False}
try:
    with tempfile.TemporaryDirectory() as folder:
        pipeline = Pipeline(Paths(Path(folder)))
        pipeline.models = ModelManager(args.models_dir)
        source = Path(__file__).resolve().parents[1] / "tests/fixtures/jfk-loop-330s.mp3"
        jid = pipeline.store.new_job("JFK 330s", {"kind": "file", "path": str(source)}, "B1", True)
        cancel = threading.Event()

        def progress(message, fraction):
            if pipeline.store.job(jid)["checkpoint"] >= 1 and "تبدیل گفتار به متن" in message:
                cancel.set()

        try:
            pipeline.prepare(jid, progress=progress, cancel=cancel)
        except Cancelled:
            pass
        report["checkpoint_after_cancellation"] = pipeline.store.job(jid)["checkpoint"]
        assert report["checkpoint_after_cancellation"] == 1
        assert pipeline.store.job(jid)["state"] == "cancelled"
        assert pipeline.store.decks() == []
        pipeline.prepare(jid)
        report["completed_chunks"] = pipeline.store.job(jid)["checkpoint"]
        report["transcript_segments"] = len(pipeline.store.segments(jid))
        candidates = pipeline.store.candidates(jid)
        report["distinct_candidates"] = len(candidates)
        report["maximum_frequency"] = max(c.frequency for c in candidates)
        assert report["completed_chunks"] == 6
        assert report["maximum_frequency"] >= 10
        selected = [c for c in candidates if c.selected]
        assert selected
        pipeline.confirm(jid, candidates, "JFK 330s")
        result = pipeline.generate(jid)
        report["cards_generated"] = len(pipeline.store.library(deck_id=result["deck_id"]))
        assert report["cards_generated"] == len(selected)
        assert source.exists()
        assert not list(pipeline.paths.temp.iterdir())
        report["passed"] = True
except Exception:
    import traceback

    report["error"] = traceback.format_exc()
report["elapsed_seconds"] = round(time.monotonic() - start, 2)
args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
print(json.dumps(report, ensure_ascii=False, indent=2))
raise SystemExit(0 if report["passed"] else 1)
