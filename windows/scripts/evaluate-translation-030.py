"""Compare actual local models and check contextual senses on original challenge sentences."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from vocabcast.config import Paths
from vocabcast.domain import Segment
from vocabcast.enrichment import LocalTranslator
from vocabcast.lexical_evidence import persian_key
from vocabcast.pipeline import Pipeline


def passed(text, phrases):
    return any(persian_key(word) in persian_key(text) for word in phrases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads((Path(__file__).resolve().parents[1] / "tests/fixtures/translation_context_030.json")
                       .read_text(encoding="utf8"))
    with TemporaryDirectory() as temp:
        pipeline = Pipeline(Paths(Path(temp)))
        pipeline.models.root = args.models_dir
        hplt = LocalTranslator(pipeline.models.path("translate-hplt"), 2, hplt=True)
        baseline = LocalTranslator(pipeline.models.path("translate-en-fa"), 2)
        enricher = pipeline.create_enricher(True, lambda *_: None, None)
        jid = pipeline.store.new_job("Context pairs", {"kind": "text", "batch_cards": True}, "A1", True)
        results = []
        for i, case in enumerate(cases):
            candidates = pipeline.analyze(jid, [Segment(case["text"], passage=i)], "A1", True,
                                          lambda *_: None, None)
            found = [c for c in candidates if c.item == case["item"]]
            old = baseline.translate(case["text"])
            raw = hplt.translate(case["text"])
            if not found:
                answer, sent, state = "", "", "not extracted"
            else:
                found.sort(key=lambda c: (not c.ambiguous, bool(c.extra.get("preview_persian"))), reverse=True)
                card = enricher.generate_batch(found[0], "Context pairs")
                answer, sent, state = card.persian, card.source_translation, card.answer_status
            results.append({
                "source": case["text"], "item": case["item"], "baseline": old, "hplt_direct": raw,
                "contextual": sent, "answer": answer, "answer_status": state,
                "baseline_anchor": passed(old, case["quote"]), "hplt_anchor": passed(raw, case["quote"]),
                "contextual_anchor": passed(sent, case["quote"]), "answer_anchor": passed(answer, case["mean"]),
            })
    summary = {key: sum(row[key] for row in results)
               for key in ("baseline_anchor", "hplt_anchor", "contextual_anchor", "answer_anchor")}
    print(f"{len(results)} contexts:", summary)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps({"summary": summary, "cases": results}, indent=2, ensure_ascii=False),
                           encoding="utf8")


if __name__ == "__main__":
    main()
