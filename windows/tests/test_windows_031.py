from conftest import seed_deck
from vocabcast.cardview import card_html, morphology_html, quick_answer
from vocabcast.domain import SOURCE_TRANSLATION_PENDING, Segment
from vocabcast.enrichment import Enricher
from vocabcast.translation import ContextTranslation, has_persian_phrase, persian_phrase_text


def batch_candidate(pipeline, sentence, word):
    jid = pipeline.store.new_job("Context", {"kind": "text", "batch_cards": True}, "A1", True)
    candidates = pipeline.analyze(
        jid, [Segment(sentence, start=12.5, passage=3)], "A1", True, lambda *_: None, None
    )
    return next(c for c in candidates if c.item == word)


def test_persian_word_boundary_does_not_match_the_end_of_an_unrelated_word():
    assert not has_persian_phrase(persian_phrase_text("این آزمایش به جلوگیری کمک کرد."), ["رد"])
    assert has_persian_phrase(persian_phrase_text("پزشک احتمال عفونت را رَد كرد."), ["رد کرد"])
    assert has_persian_phrase(persian_phrase_text("در سطح آماری معنی‌دار بود."), ["معنی‌دار"])


class SampleTranslator:
    name = "Regression fixture"

    def __init__(self, responses):
        self.responses = responses

    def translate(self, text, *, cancel=None):
        return self.responses.get(text, "")


def test_disallow_preventative_translation_for_a_diagnostic_expression(pipeline):
    original = "The scan helped rule out an injury."
    rewritten = "The scan helped confirm the absence of an injury."
    candidate = batch_candidate(pipeline, original, "rule out")
    dangerous = "این اسکن به جلوگیری از بروز آسیب کمک کرد."
    valid = "این اسکن به تأیید عدم وجود آسیب کمک کرد."
    enricher = Enricher(pipeline.lexicon, SampleTranslator({original: dangerous, rewritten: valid}))
    card = enricher.generate_batch(candidate, "Diagnostics")
    assert card.source_translation == valid
    assert card.source_sentence == original and card.start == 12.5 and card.passage == 3
    assert card.sentence_translation_status == "suggested"
    assert "controlled English paraphrase" in " ".join(card.provenance)
    assert card.example_translation == "پزشک برای رد احتمال عفونت درخواست آزمایش داد."
    assert len(card.example_translations) == 1
    html = card_html(card.to_dict())
    assert "ترجمهٔ پیشنهادی جملهٔ منبع" in html
    assert "نمی‌توانیم احتمال یک توضیح دیگر را رد کنیم." in html

    enricher.context = ContextTranslation(pipeline.lexicon, [SampleTranslator({original: dangerous})])
    incomplete = enricher.generate_batch(candidate, "Diagnostics")
    assert not incomplete.source_translation
    assert SOURCE_TRANSLATION_PENDING in incomplete.warnings
    assert quick_answer(incomplete.to_dict()) == "منتفی دانستن"


def test_negation_is_required_for_cannot_rule_out(pipeline):
    candidate = batch_candidate(pipeline, "Doctors cannot rule out the infection.", "rule out")
    context = ContextTranslation(pipeline.lexicon)
    rule = context.rule_for(candidate)
    assert not context.acceptable(candidate.sentence, "پزشکان احتمال عفونت را رد کردند.", rule)
    assert context.acceptable(candidate.sentence, "پزشکان نمی‌توانند احتمال عفونت را رد کنند.", rule)


def test_comparable_clauses_keep_distinct_senses(pipeline):
    flat = batch_candidate(pipeline, "The engineer placed the battery on a flat surface.", "flat")
    battery = batch_candidate(pipeline, "The phone battery was completely flat at noon.", "flat")
    current = batch_candidate(pipeline, "The current took the boat downstream after the storm.", "current")
    phrase = batch_candidate(pipeline, "The business only breaks even when sales cover the rent.", "break even")
    enricher = Enricher(pipeline.lexicon)
    assert flat.key != battery.key and "صاف" in enricher.preview_meaning(flat)
    assert "شارژ" in enricher.preview_meaning(battery)
    assert "جریان آب" in enricher.preview_meaning(current)
    assert "سربه‌سر" in enricher.preview_meaning(phrase)


def test_financial_and_plain_statistical_contexts_do_not_overwrite_unrelated_terms(pipeline):
    text = "The difference was statistically significant in both samples."
    candidate = batch_candidate(pipeline, text, "significant")
    rough = "تفاوت از نظر آماری در هر دو نمونه قابل توجه بود."
    enricher = Enricher(pipeline.lexicon, SampleTranslator({text: rough}))
    assert "معنادار" in enricher.generate_batch(candidate, "Stats").source_translation
    text = "The leak caused significant damage to the ceiling."
    candidate = batch_candidate(pipeline, text, "significant")
    rough = "نشت آسیب قابل توجهی به سقف وارد کرد."
    enricher = Enricher(pipeline.lexicon, SampleTranslator({text: rough}))
    assert enricher.generate_batch(candidate, "Building").source_translation == rough


def test_edit_uses_new_answer_and_clears_stale_example_without_changing_schedule(store):
    deck, candidate, original = seed_deck(store)
    before = store.library()[0]
    content = before["content"]
    content.update(
        persian="مدارک", contextual_meaning="مدرک برای این ادعا",
        simple_example="The evidence was genuine.", source_translation="شواهد بیشتری لازم داریم.",
    )
    store.edit_card(deck, candidate.key, content)
    row = store.library()[0]
    assert quick_answer(row["content"]) == "مدارک"
    assert row["content"]["source_sentence"] == original.source_sentence
    assert row["content"]["sentence_translation_status"] == "manual"
    assert row["content"]["example_translation"] == ""
    assert row["fsrs"] == before["fsrs"] and row["due"] == before["due"]


def test_prefix_hyphen_uses_left_to_right_order():
    html = morphology_html({"item": "unhelpful", "morphology": [
        {"part": "un-", "meaning_fa": "نفی", "meaning_en": "negation"},
    ]})
    assert '<p dir="ltr"><b>un-</b></p>' in html


def test_same_sentence_can_contain_both_physical_carriage_and_an_experiment(pipeline):
    text = "They carried out the heavy boxes after the experiment."
    literal = batch_candidate(pipeline, text, "carry out")
    assert literal.extra["editorial_id"] == "carry out.literal"
    engine = SampleTranslator({
        text: "آنها جعبه‌های سنگین را بعد از آزمایش انجام دادند.",
        "They carried the heavy boxes outside after the experiment.": "آنها جعبه‌های سنگین را بعد از آزمایش بیرون بردند.",
    })
    enricher = Enricher(pipeline.lexicon, engine)
    assert enricher.generate_batch(literal, "Science").source_translation.endswith("بیرون بردند.")
    task = batch_candidate(pipeline, "We carried out an inspection of the boxes.", "carry out")
    assert task.extra["editorial_id"] != "carry out.literal"
    assert "انجام" in enricher.preview_meaning(task)
