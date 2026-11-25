import csv
import io
import threading

import pytest

from conftest import seed_deck
from vocabcast.config import ASSETS
from vocabcast.domain import Cancelled, UserError
from vocabcast.exporting import export_anki


def test_real_transcript_to_preview_confirmation_and_persistent_cards(pipeline, tmp_path):
    transcript = tmp_path / "source.txt"
    transcript.write_text("We need evidence. Evidence improves comprehension.", encoding="utf8")
    jid = pipeline.store.new_job("آموزش", {"kind": "transcript", "path": str(transcript)}, "A1", True)
    result = pipeline.prepare(jid)
    assert result["kind"] == "preview"
    assert pipeline.store.decks() == []
    assert pipeline.store.job(jid)["confirmed"] is None
    candidates = pipeline.store.candidates(jid)
    for c in candidates:
        c.selected = c.item == "evidence"
        if c.selected:
            c.extra["manual"] = {
                "persian": "شواهد",
                "source_translation": "به شواهد نیاز داریم.",
                "definition": "facts that help show what is true",
                "simple_example": "This is useful evidence.",
                "example_translation": "این شواهد مفید است.",
            }
    with pytest.raises(UserError):
        pipeline.generate(jid)
    pipeline.confirm(jid, candidates, "آموزش")
    result = pipeline.generate(jid)
    assert result["kind"] == "completed"
    assert pipeline.store.stats()["total"] == 1
    assert pipeline.store.library()[0]["content"]["source_sentence"] == "We need evidence."
    assert pipeline.store.segments(jid) == []
    assert pipeline.store.job(jid)["spec"] == {}
    assert transcript.is_file()


def test_failed_model_requirement_preserves_job_and_user_file(pipeline):
    source = ASSETS / "smoke/jfk.mp3"
    jid = pipeline.store.new_job("Audio", {"kind": "file", "path": str(source)})
    with pytest.raises(UserError, match="مدل"):
        pipeline.prepare(jid)
    assert source.is_file()
    assert pipeline.store.job(jid)["state"] == "failed"
    assert not list(pipeline.paths.temp.iterdir())
    assert pipeline.store.decks() == []


def test_cancel_and_restart_do_not_present_partial_transcription(pipeline, tmp_path):
    path = tmp_path / "source.txt"
    path.write_text("Evidence matters.")
    jid = pipeline.store.new_job("Source", {"kind": "transcript", "path": str(path)})
    event = threading.Event()
    event.set()
    with pytest.raises(Cancelled):
        pipeline.prepare(jid, cancel=event)
    assert pipeline.store.job(jid)["state"] == "cancelled"
    assert not pipeline.store.candidates(jid)
    pipeline.store.update_job(jid, state="running")
    pipeline.store.recover_jobs()
    assert pipeline.store.job(jid)["state"] == "interrupted"
    result = pipeline.prepare(jid)
    assert result["kind"] == "preview"


def test_refilter_is_lower_bound_and_preserves_manual_selection(pipeline, tmp_path):
    path = tmp_path / "source.txt"
    path.write_text("Comprehension involves complexity.")
    jid = pipeline.store.new_job("Source", {"kind": "transcript", "path": str(path)}, "A1", True)
    pipeline.prepare(jid)
    candidates = pipeline.store.candidates(jid)
    target = next(c for c in candidates if c.item == "comprehension")
    target.selected = False
    pipeline.store.save_candidates(jid, candidates)
    pipeline.refilter(jid, "B1", False)
    rows = pipeline.store.candidates(jid)
    assert rows and all(c.level in ("B1", "B2", "C1", "C2") for c in rows)
    assert not next(c for c in rows if c.item == "comprehension").selected


def test_anki_export_unicode_field_mapping_and_html_escape(store, tmp_path):
    did, candidate, card = seed_deck(store, "Source <unsafe>")
    category = store.add_category("آموزش")
    store.edit_deck(did, "Source <unsafe>", category)
    target = tmp_path / "cards.tsv"
    assert export_anki(store, target, did) == 1
    text = target.read_text(encoding="utf8")
    assert text.startswith("#separator:tab\n#html:true\n#columns:")
    rows = list(csv.reader(io.StringIO("\n".join(text.splitlines()[3:])), delimiter="\t"))
    assert rows[0][0] == "evidence"
    assert "شواهد" in rows[0][1]
    assert rows[0][2] == "Source &lt;unsafe&gt;"
    assert rows[0][3] == "آموزش"
    assert rows[0][5] == candidate.key
    assert "<unsafe>" not in rows[0][1]
