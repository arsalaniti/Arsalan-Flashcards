from datetime import datetime, timedelta, timezone

import pytest
from fsrs import Card, Scheduler, State

from conftest import seed_deck
from vocabcast.domain import UserError
from vocabcast.storage import Store


def test_confirmation_is_enforced(store):
    _, candidate, card = seed_deck(store)
    jid = store.new_job("Unconfirmed", {})
    with pytest.raises(UserError, match="تأیید"):
        store.commit_deck(jid, [candidate], {candidate.key: card})
    assert len(store.decks()) == 1


def test_cross_source_dedup_preserves_relationships(store):
    first, candidate, _ = seed_deck(store, "First source")
    second, _, _ = seed_deck(store, "Second source")
    assert first != second
    assert store.stats()["total"] == 1
    assert len(store.sources(candidate.key)) == 2
    assert len(store.library(deck_id=first)) == 1
    assert len(store.library(deck_id=second)) == 1


def test_persistence_after_reopening(store):
    seed_deck(store)
    reopened = Store(store.path)
    assert reopened.stats()["total"] == 1
    assert reopened.library()[0]["content"]["persian"] == "شواهد"


def test_review_state_survives_a_separate_python_process(store):
    import json
    import subprocess
    import sys
    from pathlib import Path

    seed_deck(store)
    row = store.library()[0]
    store.rate(row["id"], 3, row["version"])
    code = """import json,sys
sys.stdout.reconfigure(encoding='utf8')
from pathlib import Path
from vocabcast.storage import Store
s=Store(Path(sys.argv[1]));r=s.library()[0]
card=s.rate(r['id'],3,r['version'])
print(json.dumps({'item':r['item'],'persian':r['content']['persian'],'due':card.due.isoformat()},ensure_ascii=False))
"""
    result = subprocess.check_output(
        [sys.executable, "-c", code, str(store.path)],
        cwd=Path(__file__).resolve().parents[1],
        encoding="utf8",
    )
    reported = json.loads(result)
    assert reported["persian"] == "شواهد"
    assert store.library()[0]["due"] == reported["due"]
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 2


@pytest.mark.parametrize("rating", [1, 2, 3, 4])
def test_fsrs_ratings_persist_utc_schedule_and_history(store, rating):
    seed_deck(store)
    store.set_setting("scheduler", Scheduler(enable_fuzzing=False).to_json())
    row = store.library()[0]
    at = datetime(2026, 11, 23, 23, 59, tzinfo=timezone.utc)
    updated = store.rate(row["id"], rating, row["version"], at=at)
    assert updated.due > at
    assert updated.last_review == at
    reopened = Store(store.path).library()[0]
    assert Card.from_json(reopened["fsrs"]).due == updated.due
    with store.connect() as db:
        history = db.execute("SELECT * FROM reviews").fetchall()
    assert len(history) == 1
    assert history[0]["rating"] == rating
    assert history[0]["fsrs_version"] == "6.3.3"


def test_learning_review_lapse_and_timezone_change(store):
    seed_deck(store)
    store.set_setting("scheduler", Scheduler(enable_fuzzing=False).to_json())
    at = datetime(2026, 11, 23, 23, 59, tzinfo=timezone.utc)
    row = store.library()[0]
    first = store.rate(row["id"], 3, row["version"], at=at)
    row = store.library()[0]
    second = store.rate(
        row["id"], 3, row["version"], at=first.due.astimezone(timezone(timedelta(hours=3, minutes=30)))
    )
    assert second.state == State.Review
    row = store.library()[0]
    lapse = store.rate(row["id"], 1, row["version"], at=second.due)
    assert lapse.state == State.Relearning
    assert lapse.last_review.tzinfo == timezone.utc


def test_duplicate_click_and_stale_review_are_safe(store):
    seed_deck(store)
    row = store.library()[0]
    first = store.rate(row["id"], 3, row["version"], request_id="same-request")
    duplicate = store.rate(row["id"], 3, row["version"], request_id="same-request")
    assert duplicate.due == first.due
    with pytest.raises(UserError, match="قبلاً"):
        store.rate(row["id"], 4, row["version"])
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 1


def test_clock_going_backwards_is_rejected(store):
    seed_deck(store)
    row = store.library()[0]
    at = datetime(2026, 11, 23, tzinfo=timezone.utc)
    store.rate(row["id"], 3, row["version"], at=at)
    row = store.library()[0]
    with pytest.raises(UserError, match="ساعت"):
        store.rate(row["id"], 3, row["version"], at=at - timedelta(hours=2))


def test_known_words_leave_queue_without_losing_progress(store):
    _, candidate, _ = seed_deck(store)
    original = store.library()[0]["fsrs"]
    store.set_known(candidate.key, True)
    assert store.library(due_only=True) == []
    store.set_known(candidate.key, False)
    assert store.library()[0]["fsrs"] == original
    assert len(store.library(due_only=True)) == 1


def test_backup_restore_and_invalid_backup(store, tmp_path):
    did, _, _ = seed_deck(store)
    category = store.add_category("روان‌شناسی")
    store.edit_deck(did, "منبع فارسی", category)
    backup = tmp_path / "backup.sqlite3"
    store.backup(backup)
    store.edit_deck(did, "Changed", None)
    store.restore(backup)
    assert store.decks()[0]["title"] == "منبع فارسی"
    assert store.decks()[0]["category"] == "روان‌شناسی"
    invalid = tmp_path / "invalid.sqlite3"
    invalid.write_bytes(b"not a database")
    with pytest.raises(UserError):
        store.restore(invalid)
    assert store.stats()["total"] == 1


def test_user_edits_do_not_change_source_or_review(store):
    seed_deck(store)
    row = store.library()[0]
    content = dict(row["content"])
    content["persian"] = "شواهد و مدارک"
    store.edit_card(row["deck_id"], row["id"], content)
    assert store.library()[0]["fsrs"] == row["fsrs"]
    content["source_sentence"] = "Invented quotation"
    with pytest.raises(ValueError):
        store.edit_card(row["deck_id"], row["id"], content)
