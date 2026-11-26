from __future__ import annotations

import csv
import html
from pathlib import Path

from .cardview import card_html as card_html


def export_anki(store, target: Path, deck_id=None, *, named_deck=False):
    """UTF-8 TSV: Anki native text import directives; no review-history reinterpretation."""
    target = Path(target)
    temporary = target.with_name(target.name + ".partial")
    rows = store.library(deck_id=deck_id, deduplicate=False)
    decks = {d["id"]: d for d in store.decks()}
    categories = {did: d.get("category") or "" for did, d in decks.items()}
    grouped = {}
    for row in rows:
        grouped.setdefault(row["id"], []).append(row)
    try:
        with temporary.open("w", encoding="utf-8", newline="") as output:
            output.write(
                "#separator:tab\n#html:true\n#columns:Front\tBack\tSource\tCategory\tCEFR\tVocabCastId\n"
            )
            if named_deck and deck_id in decks:
                name = " ".join(decks[deck_id]["title"].split())
                output.write(f"#deck:VocabCast::{name}\n")
            writer = csv.writer(output, delimiter="\t", lineterminator="\n")
            for sources in grouped.values():
                row = sources[0]
                content = row["content"]
                writer.writerow(
                    [
                        html.escape(content["item"]),
                        "\n<hr>\n".join(card_html(source["content"]) for source in sources),
                        html.escape("; ".join(dict.fromkeys(source["title"] for source in sources))),
                        html.escape(
                            "; ".join(
                                dict.fromkeys(
                                    categories.get(source["deck_id"], "")
                                    for source in sources
                                    if categories.get(source["deck_id"], "")
                                )
                            )
                        ),
                        content.get("level") or "Unknown",
                        row["id"],
                    ]
                )
        temporary.replace(target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return len(grouped)


def export_package(store, target: Path, deck_id):
    """Make a per-deck Anki package with stable note GUIDs and no imported review schedule."""
    import hashlib
    import itertools
    import sqlite3
    from contextlib import closing
    import time
    from tempfile import TemporaryDirectory
    from zipfile import ZIP_DEFLATED, ZipFile

    import genanki

    target = Path(target)
    setup = next(d for d in store.decks() if d["id"] == deck_id)
    rows = store.library(deck_id=deck_id)
    model = genanki.Model(
        2089026317, "VocabCast · English–Persian",
        fields=[{"name": name} for name in ("Word", "Level", "IPA", "Details", "Source", "Category")],
        templates=[{
            "name": "Vocabulary", "qfmt": '<div dir="ltr">{{Word}}<br><small>{{Level}} {{IPA}}</small></div>',
            "afmt": "{{FrontSide}}<hr id=answer>{{Details}}",
        }],
        css=".card{font:20px sans-serif;text-align:start;line-height:1.55;padding:12px} h2{margin-bottom:8px}",
    )
    stable_id = int.from_bytes(hashlib.sha256(deck_id.encode()).digest()[:6], "big")
    deck = genanki.Deck(stable_id, "VocabCast::" + " ".join(setup["title"].split()))
    for row in rows:
        content = row["content"]
        tags = [f"CEFR_{content['level']}"] if content.get("level") else ["CEFR_Unknown"]
        if content.get("answer_status") == "pending":
            tags.append("VocabCast_NeedsMeaning")
        deck.add_note(genanki.Note(
            model=model, guid=genanki.guid_for("VocabCast", deck_id, row["id"]), tags=tags,
            fields=[
                html.escape(content["item"]), html.escape(content.get("level") or "Unknown"),
                html.escape(content.get("ipa", "")), card_html(content),
                html.escape(row["title"]), html.escape(setup.get("category") or ""),
            ],
        ))
    temp_apkg = target.with_name(target.name + ".partial")
    try:
        with TemporaryDirectory(prefix="vocabcast-anki-") as scratch:
            database = Path(scratch) / "collection.anki2"
            package = genanki.Package(deck)
            now = time.time()
            with closing(sqlite3.connect(database)) as db, db:
                package.write_to_db(db.cursor(), now, itertools.count(int(now * 1000)))
            with ZipFile(temp_apkg, "w", compression=ZIP_DEFLATED) as archive:
                archive.write(database, "collection.anki2")
                archive.writestr("media", "{}")
            temp_apkg.replace(target)
    except BaseException:
        temp_apkg.unlink(missing_ok=True)
        raise
    return len(rows)
