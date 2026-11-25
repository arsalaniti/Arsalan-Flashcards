import json
from pathlib import Path

import pytest

from vocabcast.dialogs import CandidateEditor
from vocabcast.domain import Segment, UserError
from vocabcast.enrichment import Enricher


CASES = json.loads((Path(__file__).parent / "fixtures/contextual_meanings.json").read_text(encoding="utf8"))[
    "cases"
]


def target(lexicon, case):
    rows = lexicon.extract([Segment(case["text"], 12.5, 18, passage=3)], "A1", True)
    found = [c for c in rows if c.item == case["item"] and c.pos == case["pos"]]
    assert len(found) == 1, [(c.item, c.pos, c.definition) for c in rows]
    return found[0]


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_contrasting_contexts_get_the_correct_bilingual_meaning_or_require_review(lexicon, case):
    candidate = target(lexicon, case)
    if case.get("expect_unselected"):
        assert candidate.ambiguous and not candidate.selected
    else:
        entry = lexicon.editorial_for(candidate)
        assert case["persian_contains"] in entry.get("persian", "")
        assert candidate.definition == entry["definition"]
        assert candidate.extra["dictionary_example"] == entry["example"]
    assert candidate.sentence == case["text"]
    assert candidate.start == 12.5 and candidate.passage == 3


def test_same_financial_sense_reuses_one_candidate_but_river_is_separate(lexicon):
    rows = lexicon.extract(
        [
            Segment(
                "The bank accepted a deposit of money. We keep savings at the bank. Trees grow by the river bank."
            )
        ],
        "A1",
        True,
    )
    banks = [c for c in rows if c.item == "bank" and c.pos == "noun"]
    assert len(banks) == 2
    assert sorted(c.frequency for c in banks) == [1, 2]
    assert len({c.key for c in banks}) == 2


def test_edited_example_never_inherits_the_translation_of_another_example(lexicon):
    case = next(c for c in CASES if c["item"] == "evidence")
    candidate = target(lexicon, case)
    candidate.extra["manual"] = {
        "simple_example": "They collected evidence yesterday.",
        "source_translation": "برای این ادعا به شواهد قابل‌اعتماد نیاز داریم.",
    }
    with pytest.raises(UserError, match="مدل فارسی"):
        Enricher(lexicon).generate(candidate, "Edited example")
    candidate.extra["manual"]["example_translation"] = "آن‌ها دیروز شواهد جمع کردند."
    card = Enricher(lexicon).generate(candidate, "Edited example")
    assert card.example_translation == "آن‌ها دیروز شواهد جمع کردند."
    assert card.source_sentence == case["text"]


def test_editorial_persian_is_visible_before_generation_and_invalidated_on_edit(qtbot, lexicon):
    candidate = target(lexicon, CASES[0])
    dialog = CandidateEditor(candidate, lexicon)
    qtbot.addWidget(dialog)
    assert "بانک" in dialog.fields["persian"].toPlainText()
    assert dialog.fields["example_translation"].toPlainText()
    dialog.fields["simple_example"].setPlainText("The bank rejected my loan request.")
    assert not dialog.fields["example_translation"].toPlainText()
    dialog.fields["definition"].setPlainText("a deliberately different meaning")
    assert not dialog.fields["persian"].toPlainText()
    dialog.apply()
    assert not candidate.extra["curated"]


def test_stale_editorial_flag_cannot_override_a_manually_changed_definition(lexicon):
    candidate = target(lexicon, CASES[0])
    candidate.extra["manual"] = {"definition": "a different reviewed meaning"}
    with pytest.raises(UserError, match="مدل فارسی"):
        Enricher(lexicon).generate(candidate, "Different meaning")


def test_wordnet_identifiers_in_the_editorial_collection_exist_for_the_same_item(lexicon):
    for entry in lexicon.editorial_entries.values():
        available = {s.name() for s in lexicon.senses(entry["item"])}
        assert set(entry.get("sense_ids", [])) <= available, entry["item"]


def test_ordinary_function_words_do_not_turn_into_chemical_elements(lexicon):
    rows = lexicon.extract([Segment("He was at home as the rain fell in the garden.")], "A1", True)
    assert not [c for c in rows if c.item in {"he", "at", "as", "in"} and c.pos == "noun"]


def test_same_spelling_in_different_parts_of_speech_keeps_distinct_meanings(lexicon):
    rows = lexicon.extract(
        [Segment("The mean of the numbers is three. What does this expression mean?")], "A1", True
    )
    meanings = [c for c in rows if c.item == "mean"]
    assert {c.pos for c in meanings} == {"noun", "verb"}
    assert len({c.key for c in meanings}) == 2
