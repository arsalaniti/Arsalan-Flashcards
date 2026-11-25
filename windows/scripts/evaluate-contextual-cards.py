"""Controlled bilingual-card regression checks with the real local translation model.

The authored contrast sentences are not media quotations or an independent language-quality benchmark.
No decks are saved and no private media is sent anywhere.
"""

import argparse
import json
import sys
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--models-dir", type=Path, required=True)
parser.add_argument("--report", type=Path, required=True)
parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1])
args = parser.parse_args()
sys.path.insert(0, str(args.project_root.resolve()))

from vocabcast import __version__  # noqa: E402 — select the source tree before importing it
from vocabcast.domain import Segment  # noqa: E402 — select the source tree before importing it
from vocabcast.enrichment import Enricher, LocalTranslator  # noqa: E402 — select the source tree before importing it
from vocabcast.lexicon import Lexicon  # noqa: E402 — select the source tree before importing it

started = time.monotonic()
lexicon = Lexicon()
translator = LocalTranslator(args.models_dir / "translate-en-fa", threads=2)
enricher = Enricher(lexicon, translator)
corpus = Path(__file__).resolve().parents[1] / "tests/fixtures/contextual_meanings.json"
cases = json.loads(corpus.read_text(encoding="utf8"))["cases"]
results = []
for case in cases:
    row = {**case, "passed": False}
    candidates = lexicon.extract([Segment(case["text"], 12.5, 18, passage=3)], "A1", True)
    found = [c for c in candidates if c.item == case["item"] and c.pos == case["pos"]]
    try:
        if len(found) != 1:
            raise ValueError("Target item/POS did not have exactly one candidate")
        candidate = found[0]
        row["ambiguous"] = candidate.ambiguous
        row["selected"] = candidate.selected
        row["sense_id"] = candidate.sense_id
        if case.get("expect_unselected"):
            if not candidate.ambiguous or candidate.selected:
                raise ValueError("Uncertain context was automatically selected")
        else:
            card = enricher.generate(candidate, "Authored contextual regression corpus")
            row["card"] = card.to_dict()
            if case["persian_contains"] not in card.persian:
                raise ValueError("Bilingual meaning did not contain the expected sense cue")
            if card.source_sentence != case["text"] or card.start != 12.5 or card.passage != 3:
                raise ValueError("Original source quotation or location changed")
        row["passed"] = True
    except Exception as exc:
        row["error"] = str(exc)
    results.append(row)
    print(f"{case['id']}: {'PASS' if row['passed'] else 'FAIL'}", flush=True)

report = {
    "application": __version__,
    "scope": "Controlled authored contrast sentences; real local translation; automatic sense/structure checks only, no independent human certification",
    "persisted_cards": 0,
    "cases": results,
    "passed_cases": sum(c["passed"] for c in results),
    "total_cases": len(results),
    "passed": all(c["passed"] for c in results),
    "elapsed_seconds": round(time.monotonic() - started, 2),
}
args.report.parent.mkdir(parents=True, exist_ok=True)
args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
print(json.dumps({k: v for k, v in report.items() if k != "cases"}, ensure_ascii=False, indent=2))
raise SystemExit(0 if report["passed"] else 1)
