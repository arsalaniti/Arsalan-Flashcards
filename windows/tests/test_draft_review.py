import sqlite3
import threading

import pytest
from PySide6.QtWidgets import QDialog

from vocabcast.dialogs import CardEditor
from vocabcast.domain import Cancelled, UserError
from vocabcast.draft_review import DraftReviewDialog
from vocabcast.pipeline import Pipeline


def ready(pipeline, tmp_path):
    source = tmp_path / "review.txt"
    source.write_text("We need evidence.", encoding="utf8")
    jid = pipeline.store.new_job("Review source", {"kind": "transcript", "path": str(source)}, "A1", True)
    pipeline.prepare(jid)
    rows = pipeline.store.candidates(jid)
    for c in rows:
        c.selected = c.item == "evidence"
        if c.selected:
            c.extra["manual"] = {"source_translation": "ما به شواهد نیاز داریم."}
    pipeline.confirm(jid, rows, "Review source")
    result = pipeline.generate(jid, review_before_save=True)
    assert result == {"kind": "draft_review", "job_id": jid}
    candidate = next(c for c in pipeline.store.candidates(jid) if c.selected)
    return jid, candidate, pipeline.store.drafts(jid)[candidate.key]


def test_deck_waits_for_review_and_drafts_resume_after_restart(pipeline, tmp_path):
    jid, candidate, draft = ready(pipeline, tmp_path)
    assert not pipeline.store.decks() and pipeline.store.stats()["total"] == 0
    with pytest.raises(UserError, match="بازبینی"):
        pipeline.save_reviewed_deck(jid)
    reopened = Pipeline(pipeline.paths)
    assert reopened.prepare(jid) == {"kind": "draft_review", "job_id": jid}
    assert reopened.store.drafts(jid)[candidate.key].to_dict() == draft.to_dict()
    result = reopened.save_reviewed_deck(jid, acknowledged=True)
    assert result["kind"] == "completed"
    assert reopened.store.library()[0]["content"]["source_sentence"] == "We need evidence."
    assert not reopened.store.drafts(jid) and not reopened.store.segments(jid)


def test_corrected_translation_is_used_by_the_saved_card(pipeline, tmp_path):
    jid, candidate, draft = ready(pipeline, tmp_path)
    content = draft.to_dict()
    content["source_translation"] = "به شواهد احتیاج داریم."
    content["simple_example"] = "The evidence supports the claim."
    content["example_translation"] = "شواهد این ادعا را تأیید می‌کنند."
    key = pipeline.edit_draft(jid, candidate.key, content)
    assert key == candidate.key
    pipeline.save_reviewed_deck(jid, acknowledged=True)
    saved = pipeline.store.library()[0]["content"]
    assert saved["source_translation"] == content["source_translation"]
    assert saved["example_translation"] == content["example_translation"]


def test_review_cannot_rewrite_the_source_or_timestamp(pipeline, tmp_path):
    jid, candidate, draft = ready(pipeline, tmp_path)
    content = draft.to_dict()
    content["source_sentence"] = "A fabricated quotation."
    with pytest.raises(ValueError, match="provenance"):
        pipeline.edit_draft(jid, candidate.key, content)
    assert pipeline.store.drafts(jid)[candidate.key].to_dict() == draft.to_dict()


def test_changed_meaning_has_a_new_identity_and_survives_restart(pipeline, tmp_path):
    jid, candidate, draft = ready(pipeline, tmp_path)
    content = draft.to_dict()
    content["definition"] = "a deliberately reviewed alternative meaning"
    key = pipeline.edit_draft(jid, candidate.key, content)
    assert key != candidate.key
    assert candidate.key not in pipeline.store.drafts(jid)
    reopened = Pipeline(pipeline.paths)
    reopened.save_reviewed_deck(jid, acknowledged=True)
    assert reopened.store.library()[0]["id"] == key


def test_editing_draft_and_candidate_is_atomic_on_database_failure(pipeline, tmp_path):
    jid, candidate, draft = ready(pipeline, tmp_path)
    content = draft.to_dict()
    content["definition"] = "a changed meaning before a simulated disk write failure"
    with pipeline.store.connect() as db:
        db.execute(
            "CREATE TRIGGER fail_draft BEFORE INSERT ON drafts BEGIN SELECT RAISE(ABORT,'test write failure'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="test write failure"):
        pipeline.edit_draft(jid, candidate.key, content)
    assert pipeline.store.drafts(jid)[candidate.key].to_dict() == draft.to_dict()
    saved = next(c for c in pipeline.store.candidates(jid) if c.selected)
    assert saved.to_dict() == candidate.to_dict()


def test_stale_draft_is_not_committed_after_candidate_changes(pipeline, tmp_path):
    jid, _, _ = ready(pipeline, tmp_path)
    rows = pipeline.store.candidates(jid)
    next(c for c in rows if c.selected).definition = "Changed after preparation"
    pipeline.store.save_candidates(jid, rows)
    with pytest.raises(UserError, match="آماده"):
        pipeline.save_reviewed_deck(jid, acknowledged=True)
    assert not pipeline.store.decks()


def test_missing_draft_returns_to_a_recoverable_preview(pipeline, tmp_path):
    jid, candidate, _ = ready(pipeline, tmp_path)
    with pipeline.store.connect() as db:
        db.execute("DELETE FROM drafts WHERE job_id=? AND key=?", (jid, candidate.key))
    assert pipeline.prepare(jid) == {"kind": "preview", "job_id": jid}
    assert pipeline.store.job(jid)["state"] == "awaiting_confirmation"
    assert not pipeline.store.job(jid)["confirmed"]
    assert not pipeline.store.decks()


def test_cancelled_final_save_keeps_drafts_for_later(pipeline, tmp_path):
    jid, candidate, draft = ready(pipeline, tmp_path)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        pipeline.save_reviewed_deck(jid, acknowledged=True, cancel=cancel)
    assert not pipeline.store.decks()
    assert pipeline.store.drafts(jid)[candidate.key].to_dict() == draft.to_dict()


def test_graphical_review_requires_acknowledgement_and_preserves_cancelled_drafts(qtbot, pipeline, tmp_path):
    jid, candidate, draft = ready(pipeline, tmp_path)
    dialog = DraftReviewDialog(pipeline, jid)
    qtbot.addWidget(dialog)
    assert not dialog.save_button.isEnabled()
    assert "evidence" in dialog.browser.toPlainText() and "شواهد" in dialog.browser.toPlainText()
    dialog.accept()
    assert dialog.result() != QDialog.Accepted
    dialog.reject()
    assert not pipeline.store.decks()
    assert pipeline.store.drafts(jid)[candidate.key].to_dict() == draft.to_dict()
    dialog.acknowledge.setChecked(True)
    assert dialog.save_button.isEnabled()
    dialog.accept()
    assert dialog.result() == QDialog.Accepted


def test_existing_card_editor_also_invalidates_an_edited_example_translation(qtbot, pipeline, tmp_path):
    _, _, draft = ready(pipeline, tmp_path)
    dialog = CardEditor(draft.to_dict())
    qtbot.addWidget(dialog)
    assert dialog.fields["example_translation"].toPlainText()
    dialog.fields["simple_example"].setPlainText("They need evidence today.")
    assert not dialog.fields["example_translation"].toPlainText()
