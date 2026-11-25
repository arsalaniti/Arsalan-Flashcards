import dataclasses

import pytest

from conftest import seed_deck
from vocabcast.domain import UserError


def test_missing_independent_example_does_not_become_a_complete_card(store):
    _, candidate, content = seed_deck(store)
    invalid = dataclasses.replace(content, simple_example="", example_translation="")
    with pytest.raises(UserError):
        invalid.validate(candidate)


def test_invented_quote_or_timestamp_is_rejected(store):
    _, candidate, content = seed_deck(store)
    with pytest.raises(ValueError):
        dataclasses.replace(content, source_sentence="Invented quote").validate(candidate)
    with pytest.raises(ValueError):
        dataclasses.replace(content, start=999).validate(candidate)


def test_manual_distinct_meaning_has_a_distinct_review_identity(qtbot, lexicon):
    from vocabcast.dialogs import CandidateEditor
    from vocabcast.domain import Segment

    candidate = next(
        c for c in lexicon.extract([Segment("We need evidence.")], "A1", True) if c.item == "evidence"
    )
    old_key = candidate.key
    dialog = CandidateEditor(candidate, lexicon)
    qtbot.addWidget(dialog)
    dialog.fields["definition"].setPlainText("a distinct manually reviewed meaning")
    dialog.apply()
    assert candidate.key != old_key
    assert candidate.sense_id.startswith("manual:")
