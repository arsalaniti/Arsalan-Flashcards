import json
from zipfile import ZipFile

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from conftest import seed_deck
from vocabcast.cardview import card_html, morphology_html, quick_answer
from vocabcast.domain import Segment, qualifies
from vocabcast.enrichment import Enricher
from vocabcast.exporting import export_anki, export_package
from vocabcast.localization import language, set_language
from vocabcast.ui import MainWindow


def batch(pipeline, text, minimum="A1", unknown=False):
    source = pipeline.paths.root / "source.txt"
    source.write_text(text, encoding="utf8")
    jid = pipeline.store.new_job(
        "نمونهٔ ویندوز", {"kind": "text", "path": str(source), "batch_cards": True}, minimum, unknown
    )
    pipeline.prepare(jid)
    return jid, pipeline.store.candidates(jid)


def test_whole_cefr_filtered_batch_is_saved_without_per_item_confirmation(pipeline):
    jid, candidates = batch(
        pipeline, "We need more evidence. The main issue is complexity. A significant change took place.", "B1"
    )
    assert len(candidates) > 1
    assert all(c.selected and qualifies(c.level, "B1", False) for c in candidates)
    assert pipeline.store.decks() == []
    pipeline.confirm(jid, candidates, "Science")
    result = pipeline.generate(jid, review_before_save=True)
    assert result["kind"] == "completed"
    saved = pipeline.store.library(deck_id=result["deck_id"])
    assert {row["id"] for row in saved} == {c.key for c in candidates}
    assert pipeline.store.segments(jid) == []
    assert all(row["content"]["answer_status"] != "pending" for row in pipeline.store.library(due_only=True))
    assert pipeline.store.stats()["due"] == len(pipeline.store.library(due_only=True))


def test_pending_answer_can_be_completed_without_losing_its_source_or_review_data(pipeline):
    jid, candidates = batch(pipeline, "A wonderful glimmerbazon shimmered.", unknown=True)
    assert candidates
    pipeline.confirm(jid, candidates, "Unknown")
    result = pipeline.generate(jid)
    pending = next(
        row for row in pipeline.store.library(deck_id=result["deck_id"]) if row["content"]["answer_status"] == "pending"
    )
    before = pending["due"]
    content = pending["content"]
    content["persian"] = "درخشش"
    content["contextual_meaning"] = "درخشش"
    pipeline.store.edit_card(pending["deck_id"], pending["id"], content)
    due = next(row for row in pipeline.store.library(due_only=True) if row["id"] == pending["id"])
    assert due["content"]["answer_status"] == "manual"
    assert due["content"]["source_sentence"] == "A wonderful glimmerbazon shimmered."
    assert due["due"] == before


def test_context_guard_and_lexical_details_do_not_split_exceptions(pipeline):
    enricher = Enricher(pipeline.lexicon)
    jid, candidates = batch(pipeline, "I replaced the flat battery yesterday. Put the battery on a flat table.", unknown=True)
    good = next(c for c in candidates if c.item == "flat" and "yesterday" in c.sentence)
    table = next(c for c in candidates if c.item == "flat" and "table" in c.sentence)
    assert not enricher.context.rule_for(table)
    card = enricher.generate_batch(good, "Batteries")
    assert quick_answer(card.to_dict()) == "خالی از شارژ"
    assert len(card.synonyms) >= 2 and "fully charged" in card.antonyms
    assert len(card.examples) >= 2 and card.source_sentence == good.sentence
    uncle = next(c for c in pipeline.lexicon.extract([Segment("My uncle is here.")], "A1", True) if c.item == "uncle")
    attested = enricher.evidence.describe(uncle, uncle.definition)
    assert all(part["part"] != "un-" for part in attested["morphology"])
    unhelpful = next(c for c in pipeline.lexicon.extract(
        [Segment("The unhelpful comment made things worse.")], "A1", True
    ) if c.item == "unhelpful")
    details = enricher.evidence.describe(unhelpful, unhelpful.definition)
    assert [part["part"] for part in details["morphology"]] == ["un-", "helpful"]


def test_anki_package_scope_and_tsv_deck_directive(store, tmp_path):
    wanted, _, _ = seed_deck(store, "حسابداری <الف>")
    seed_deck(store, "Other deck", "account", "account.n.01")
    target = tmp_path / "دسته.apkg"
    assert export_package(store, target, wanted) == 1
    with ZipFile(target) as archive:
        assert set(archive.namelist()) == {"media", "collection.anki2"}
        assert json.loads(archive.read("media")) == {}
        raw = archive.read("collection.anki2")
        assert "شواهد".encode() in raw
        assert "حسابداری".encode() in raw
        assert b"Other deck" not in raw
    text = tmp_path / "same.tsv"
    export_anki(store, text, wanted, named_deck=True)
    assert "#deck:VocabCast::حسابداری <الف>" in text.read_text(encoding="utf8")


def test_windows_languages_font_and_independent_answer_content(qtbot, pipeline, monkeypatch):
    seed_deck(pipeline.store)
    window = MainWindow(pipeline, interactive=False)
    qtbot.addWidget(window)
    window.show()
    labels = {button.text() for button in window.findChildren(QPushButton)}
    assert {"لینک آنلاین", "فایل ویدیو", "فایل صوتی"} <= labels
    assert window.import_drop.acceptDrops()
    window.show_page(3)
    assert window.review_answer.isHidden()
    assert window.review_level.text() == "B2"
    details = []
    monkeypatch.setattr(window, "show_card_dialog", lambda data, **options: details.append((data, options)))
    window.review_details()
    window.review_structure()
    assert len(details) == 2 and details[-1][1] == {"structure": True}
    assert window.review_answer.isHidden() and not any(b.isEnabled() for b in window.rating_buttons)
    window.reveal()
    assert window.review_answer.text() == "شواهد"
    assert all(b.isEnabled() for b in window.rating_buttons)
    window.show_page(4)
    window.font_size.setValue(135)
    window.language_combo.setCurrentIndex(window.language_combo.findData("en"))
    assert window.layoutDirection() == Qt.LeftToRight and language() == "en"
    assert window.heading.text() == "Settings"
    qtbot.waitUntil(lambda: window.sidebar.x() > window.heading.x(), timeout=3000)
    assert window.font_size.value() == 135
    assert "font-size: 20px" in window.styleSheet()
    window.show_page(0)
    assert window.heading.text() == "Add source"
    assert pipeline.store.get_setting("language") == "en"
    assert pipeline.store.get_setting("font_scale") == 135
    set_language("fa")


def test_card_details_include_attributed_verse_and_keep_html_safe():
    set_language("fa")
    data = {
        "item": "lamb", "source_title": "<script>", "level": "B1",
        "source_sentence": "Little lamb.", "examples": ["A lamb is young.", "A lamb stood by its mother."],
        "verse": {"text": "Little lamb, who made thee?", "author": "William Blake", "title": "The Lamb"},
    }
    markup = card_html(data)
    assert "A lamb stood by its mother." in markup and "William Blake" in markup
    assert "&lt;script&gt;" in markup and "<script>" not in markup
    assert "استثنا" in morphology_html(data)
