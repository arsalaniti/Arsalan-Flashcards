"""Regression cases found while auditing the master prompt, not mocked feature claims."""

import csv
import dataclasses
import io
import json
import os
import threading
from datetime import datetime, timedelta, timezone

import pytest

from conftest import seed_deck
from vocabcast.domain import Cancelled, Segment, UserError, generation_signature
from vocabcast.enrichment import Enricher
from vocabcast.exporting import export_anki
from vocabcast.models import ModelManager
from vocabcast.storage import SCHEMA_VERSION, Store
from vocabcast.transcripts import parse_text


def prepared(pipeline, tmp_path):
    source = tmp_path / "source.txt"
    source.write_text("We need evidence. Comprehension is important.")
    jid = pipeline.store.new_job("Original", {"kind": "transcript", "path": str(source)}, "A1", True)
    pipeline.prepare(jid)
    return jid


def manual(candidate):
    candidate.extra["manual"] = {
        "persian": "شواهد",
        "source_translation": "ما به شواهد نیاز داریم.",
        "simple_example": "We have enough evidence.",
        "example_translation": "شواهد کافی داریم.",
    }


def test_real_repeated_subtitle_is_not_removed():
    text = "1\n00:00:01,000 --> 00:00:02,000\nEvidence matters.\n\n2\n00:00:10,000 --> 00:00:11,000\nEvidence matters."
    segments = parse_text(text, "srt")
    assert len(segments) == 2
    assert [s.start for s in segments] == [1, 10]


def test_invalid_subtitle_minute_is_rejected():
    with pytest.raises(UserError):
        parse_text("1\n00:99:00,000 --> 01:40:00,000\nEvidence.", "srt")


def test_low_available_ram_uses_conservative_cpu_threads(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from vocabcast import models

    monkeypatch.setattr(
        models.psutil, "virtual_memory", lambda: SimpleNamespace(available=512 * 1024**2, total=4 * 1024**3)
    )
    profile = models.hardware(tmp_path)
    assert profile["threads"] == 1 and profile["memory_warning"]


def test_actual_overlapping_rolling_subtitle_is_deduplicated():
    text = "WEBVTT\n\n00:01.000 --> 00:03.000\nWe need\n\n00:02.000 --> 00:04.000\nWe need evidence."
    assert [s.text for s in parse_text(text, "vtt")] == ["We need", "evidence."]


def test_distinct_ambiguous_contexts_are_not_falsely_merged(lexicon):
    rows = lexicon.extract([Segment("The bank is nearby. The bank is different.")], "A1", True)
    banks = [c for c in rows if c.item == "bank" and c.pos == "noun"]
    assert len(banks) == 2 and all(c.ambiguous for c in banks)
    assert banks[0].key != banks[1].key


def test_productive_collocation_is_explicitly_unclassified(lexicon):
    rows = lexicon.extract([Segment("Strong evidence supports this claim.")], "A1", True)
    phrase = next(c for c in rows if c.item == "strong evidence")
    assert phrase.level is None and phrase.ambiguous and not phrase.selected
    assert not phrase.definition


def test_financial_editorial_meaning_is_not_forced_on_nonfinancial_asset(lexicon):
    candidate = next(
        c
        for c in lexicon.extract([Segment("Her patience is a valuable asset.")], "A1", True)
        if c.item == "asset"
    )
    assert not candidate.extra["curated"]
    assert "quality" in candidate.definition


def test_manual_meaning_and_level_survive_exclusion_and_return(pipeline, tmp_path):
    jid = prepared(pipeline, tmp_path)
    rows = pipeline.store.candidates(jid)
    target = next(c for c in rows if c.item == "evidence")
    target.definition = "a deliberately reviewed distinct meaning"
    target.sense_id = "manual:reviewed"
    target.selected = False
    target.extra["manual"] = {"definition": target.definition, "persian": "مدرک"}
    target.extra["level_override"] = "B1"
    pipeline.store.save_candidates(jid, rows)
    pipeline.refilter(jid, "C2", False)
    assert "evidence" not in [c.item for c in pipeline.store.candidates(jid)]
    pipeline.refilter(jid, "B1", False)
    reviewed = next(c for c in pipeline.store.candidates(jid) if c.item == "evidence")
    assert reviewed.level == "B1" and reviewed.sense_id == "manual:reviewed"
    assert reviewed.definition == target.definition and not reviewed.selected
    assert reviewed.extra["manual"]["persian"] == "مدرک"


def test_cancelled_refilter_does_not_relabel_old_preview_as_complete(pipeline, tmp_path):
    jid = prepared(pipeline, tmp_path)
    event = threading.Event()
    event.set()
    with pytest.raises(Cancelled):
        pipeline.refilter(jid, "C2", False, cancel=event)
    assert pipeline.store.job(jid)["minimum"] == "A1"
    assert pipeline.store.job(jid)["state"] == "cancelled"
    with pytest.raises(UserError, match="پیش‌نمایش"):
        pipeline.confirm(jid, pipeline.store.candidates(jid), "Unsafe confirmation")


def test_renamed_source_invalidates_checkpointed_card(pipeline, tmp_path):
    jid = prepared(pipeline, tmp_path)
    rows = pipeline.store.candidates(jid)
    for c in rows:
        c.selected = c.item == "evidence"
    c = next(c for c in rows if c.selected)
    manual(c)
    old = Enricher(pipeline.lexicon).generate(c, "Original")
    old.generation_signature = generation_signature(c, "Original")
    pipeline.store.save_draft(jid, c.key, old)
    pipeline.confirm(jid, rows, "Renamed source")
    pipeline.generate(jid)
    assert pipeline.store.library()[0]["content"]["source_title"] == "Renamed source"


@pytest.mark.parametrize(
    "field,value",
    [("persian", "،"), ("source_translation", "English only"), ("example_translation", "English only")],
)
def test_every_required_persian_field_must_contain_letters(store, field, value):
    _, candidate, card = seed_deck(store)
    with pytest.raises(UserError):
        dataclasses.replace(card, **{field: value}).validate(candidate)


def test_changed_part_of_speech_or_passage_cannot_forge_card(store):
    _, candidate, card = seed_deck(store)
    with pytest.raises(ValueError):
        dataclasses.replace(card, passage=123).validate(candidate)
    with pytest.raises(ValueError):
        dataclasses.replace(card, pos="verb").validate(candidate)


def test_saved_card_cannot_lose_required_contextual_meaning(store):
    seed_deck(store)
    row = store.library()[0]
    content = dict(row["content"], contextual_meaning="")
    with pytest.raises(UserError):
        store.edit_card(row["deck_id"], row["id"], content)


def test_all_source_relationships_survive_global_anki_export(store, tmp_path):
    first, _, _ = seed_deck(store, "First source")
    second, _, _ = seed_deck(store, "Second source")
    a, b = store.add_category("آموزش"), store.add_category("حسابداری")
    store.edit_deck(first, "First source", a)
    store.edit_deck(second, "Second source", b)
    target = tmp_path / "all.tsv"
    assert export_anki(store, target) == 1
    text = target.read_text(encoding="utf8")
    row = next(csv.reader(io.StringIO("\n".join(text.splitlines()[3:])), delimiter="\t"))
    assert {"First source", "Second source"} <= set(row[2].split("; "))
    assert {"آموزش", "حسابداری"} <= set(row[3].split("; "))
    assert "First source" in row[1] and "Second source" in row[1]
    assert len(store.library(category_id=b)) == 1


def test_schema_one_upgrade_preserves_review_and_preview_edits(store):
    seed_deck(store)
    row = store.library()[0]
    store.rate(row["id"], 3, row["version"])
    before = store.library()[0]["fsrs"]
    jid = store.new_job("Legacy preview", {})
    from vocabcast.domain import Candidate

    candidate = Candidate("word", "manual:old", "noun", "B2", "reviewed definition", "A word.", None, 1)
    store.save_candidates(jid, [candidate])
    with store.connect() as db:
        db.execute("DROP TABLE candidate_edits")
        db.execute("PRAGMA user_version=1")
    reopened = Store(store.path)
    assert reopened.library()[0]["fsrs"] == before
    assert reopened.candidate_edits(jid)[candidate.key].definition == "reviewed definition"
    with reopened.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 1


def test_backup_path_with_unicode_and_uri_reserved_characters(store, tmp_path):
    seed_deck(store)
    backup = tmp_path / "پشتیبان #1 & reviewed.sqlite3"
    store.backup(backup)
    other = Store(tmp_path / "restored.sqlite3")
    other.restore(backup)
    assert other.library()[0]["content"]["persian"] == "شواهد"


def test_review_today_uses_local_midnight_and_excludes_next_day(store):
    seed_deck(store)
    for at in [
        datetime(2026, 11, 23, 20, 29, tzinfo=timezone.utc),
        datetime(2026, 11, 23, 20, 31, tzinfo=timezone.utc),
        datetime(2026, 11, 24, 20, 30, tzinfo=timezone.utc),
    ]:
        row = store.library()[0]
        store.rate(row["id"], 3, row["version"], at=at)
    now = datetime(2026, 11, 24, 10, tzinfo=timezone(timedelta(hours=3, minutes=30)))
    assert store.review_dashboard(now) == {"reviews_today": 1, "words_today": 1, "new": 0}


def test_request_id_cannot_represent_another_rating(store):
    seed_deck(store)
    row = store.library()[0]
    store.rate(row["id"], 3, row["version"], request_id="unique")
    with pytest.raises(UserError):
        store.rate(row["id"], 1, row["version"], request_id="unique")
    with pytest.raises(UserError):
        store.rate(row["id"], 3, row["version"], at=datetime(2026, 1, 1))


def test_same_size_model_modification_is_not_reported_ready(tmp_path):
    spec = {"models": {"tiny": {"revision": "pinned", "files": [{"name": "model.bin", "size": 4}]}}}
    manager = ModelManager(tmp_path, spec)
    folder = manager.path("tiny")
    folder.mkdir()
    model = folder / "model.bin"
    model.write_bytes(b"good")
    (folder / "verified.json").write_text(
        json.dumps({"revision": "pinned", "files": {"model.bin": model.stat().st_mtime_ns}})
    )
    assert manager.ready("tiny")
    old = model.stat().st_mtime_ns
    model.write_bytes(b"bad!")
    os.utime(model, ns=(old + 2000000000, old + 2000000000))
    assert not manager.ready("tiny")


def test_repaired_editorial_idiom_explains_literal_difference(lexicon):
    c = next(
        c
        for c in lexicon.extract([Segment("A game can break the ice.")], "A1", True)
        if c.item == "break the ice"
    )
    manual(c)
    card = Enricher(lexicon).generate(c, "Actual source")
    assert card.literal_english and card.literal_persian and card.usage_note
    assert not any("local M2M100" in entry for entry in card.provenance)


def test_no_selected_candidates_disables_generate(qtbot, pipeline, tmp_path):
    from vocabcast.ui import MainWindow

    jid = prepared(pipeline, tmp_path)
    window = MainWindow(pipeline, interactive=False)
    qtbot.addWidget(window)
    window.load_preview(jid)
    window.select_visible(False)
    assert not window.generate_button.isEnabled()


def test_first_run_opens_graphical_model_settings_without_download(qtbot, pipeline):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QPushButton
    from vocabcast.ui import MainWindow

    window = MainWindow(pipeline)
    qtbot.addWidget(window)

    def click_setup():
        dialog = QApplication.activeModalWidget()
        next(b for b in dialog.findChildren(QPushButton) if b.text() == "راه‌اندازی مدل‌ها").click()

    QTimer.singleShot(20, click_setup)
    window.first_run()
    assert window.stack.currentIndex() == 4
    assert pipeline.store.get_setting("onboarding_done")
    assert not pipeline.models.ready("whisper-tiny")
