import pytest

from vocabcast.domain import LEVELS, Segment, qualifies


@pytest.mark.parametrize("minimum", LEVELS)
def test_lower_bound_means_all_levels_at_or_above(minimum):
    included = [x for x in LEVELS if qualifies(x, minimum, False)]
    assert included == list(LEVELS[LEVELS.index(minimum) :])


def test_unknown_never_masquerades_as_c2():
    assert not qualifies(None, "C2", False)
    assert qualifies(None, "C2", True)
    with pytest.raises(ValueError):
        qualifies("B1", "B3", False)


def test_real_cefr_resources_cover_six_levels(lexicon):
    assert {level for values in lexicon.levels.values() for level, _ in values} == set(LEVELS)
    assert len(lexicon.levels) > 8000
    assert lexicon.classify("comprehension", "noun")[0] == "B2"
    assert lexicon.classify("neuroplasticity", "noun")[0] is None


def test_repeated_same_word_and_meaning_is_one_candidate(lexicon):
    rows = lexicon.extract(
        [Segment("Evidence matters. We need evidence. The evidence is reliable.", 4, 20)], "A1", True
    )
    evidence = [c for c in rows if c.item == "evidence"]
    assert len(evidence) == 1
    assert evidence[0].frequency == 3
    assert evidence[0].sentence == "Evidence matters."
    assert evidence[0].start == 4


def test_inflections_and_distinct_expressions(lexicon):
    rows = lexicon.extract(
        [Segment("She gave up smoking. They give up easily. We carry out the plan.")], "A1", True
    )
    items = {r.item: r for r in rows}
    assert "give up" in items and "carry out" in items
    assert items["give up"].frequency == 2
    assert items["give up"].key != items["carry out"].key
    assert any("gave up" in form for form in items["give up"].forms)


def test_separable_phrase_and_idiom(lexicon):
    rows = lexicon.extract([Segment("They gave it up. A game can break the ice.")], "A1", True)
    assert {"give up", "break the ice"} <= {c.item for c in rows}


def test_phrasal_verb_does_not_jump_across_another_verb(lexicon):
    rows = lexicon.extract([Segment("Ask what you can do for your country.")], "A1", True)
    assert "ask for" not in {c.item for c in rows}


def test_synonym_example_is_not_presented_as_target_word_example(lexicon):
    rows = lexicon.extract([Segment("And so we kept learning.")], "A1", True)
    phrase = next(c for c in rows if c.item == "and so")
    assert phrase.extra["dictionary_example"] != "then he left"
    if phrase.extra["dictionary_example"]:
        assert "and so" in phrase.extra["dictionary_example"]
    else:
        assert not phrase.selected


def test_no_arbitrary_candidate_limit(lexicon):
    words = sorted({word for word, pos in lexicon.levels if pos == "noun" and word.isalpha()})[:650]
    rows = lexicon.extract([Segment(". ".join(words) + ".")], "A1", True)
    assert len(rows) >= 600
    assert set(words) <= {form.lower() for candidate in rows for form in candidate.forms}


def test_accented_english_lexical_items_are_not_split():
    from vocabcast.lexicon import tokens

    assert tokens("A café with a naïve façade.") == ["a", "café", "with", "a", "naïve", "façade"]


def test_distinct_dictionary_senses_remain_distinct(lexicon):
    financial, _, _ = lexicon.choose_sense(
        "bank", "The financial institution accepts deposits of money.", "n"
    )
    river, _, _ = lexicon.choose_sense("bank", "The sloping land beside a body of water.", "n")
    assert financial is not None and river is not None
    assert financial.name() != river.name()


def test_b1_preview_excludes_lower_levels(lexicon):
    rows = lexicon.extract([Segment("Learning improves comprehension and creates complexity.")], "B1", False)
    assert "comprehension" in {c.item for c in rows}
    assert all(c.level in ("B1", "B2", "C1", "C2") for c in rows)
