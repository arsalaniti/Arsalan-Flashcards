"""Compare full-card translation on unseen contextual examples with explicit meaning checks."""
import argparse
import json
import re
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory

from vocabcast.config import Paths
from vocabcast.domain import Segment
from vocabcast.lexical_evidence import persian_key
from vocabcast.pipeline import Pipeline

FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/translation_context_031.json"
NORMAL = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "أ": "ا", "إ": "ا", "ؤ": "و", "\u200c": "", "\u0640": ""})


def words(text):
    text = unicodedata.normalize("NFKC", text).translate(NORMAL)
    text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
    return " " + " ".join(re.findall(r"[^\W_]+", text)) + " "


def includes(text, alternatives):
    return any(words(term) in text for term in alternatives)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads(FIXTURE.read_text(encoding="utf8"))
    with TemporaryDirectory() as temp:
        pipeline = Pipeline(Paths(Path(temp)))
        pipeline.models.root = args.models_dir
        enricher = pipeline.create_enricher(True, lambda *_: None, None)
        if len(enricher.context.engines) != 2:
            raise SystemExit("Both verified real translation models must load for this comparison.")
        jid = pipeline.store.new_job("Context benchmark", {"kind": "text", "batch_cards": True}, "A1", True)
        results = []
        for i, case in enumerate(cases, 1):
            candidates = pipeline.analyze(jid, [Segment(case["text"], passage=i)], "A1", True,
                                          lambda *_: None, None)
            candidate = next((c for c in candidates if c.item == case["item"]), None)
            card = enricher.generate_batch(candidate, "Context benchmark") if candidate else None
            quote, mean = (card.source_translation, card.persian) if card else ("", "")
            result = words(quote)
            missing = [group for group in case["required"] if not includes(result, group)]
            forbidden = [term for term in case.get("forbidden", []) if includes(result, [term])]
            results.append({
                "source": case["text"], "item": case["item"], "translation": quote, "answer": mean,
                "missing_groups": missing, "forbidden_matches": forbidden,
                "translation_pass": bool(quote and not missing and not forbidden),
                "answer_pass": any(persian_key(stem) in persian_key(mean) for stem in case["mean"]),
                "translation_status": card.sentence_translation_status if card else "not_extracted",
            })
    summary = {
        "total": len(results),
        "translation_checks_passed": sum(row["translation_pass"] for row in results),
        "answer_checks_passed": sum(row["answer_pass"] for row in results),
        "translations_omitted": sum(not row["translation"] for row in results),
        "forbidden_phrases_present": sum(bool(row["forbidden_matches"]) for row in results),
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps({"summary": summary, "cases": results}, indent=2, ensure_ascii=False),
                           encoding="utf8")
    print(summary)


if __name__ == "__main__":
    main()
