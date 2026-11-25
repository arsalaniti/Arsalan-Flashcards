from __future__ import annotations

import csv
import html
from pathlib import Path

from .domain import timestamp


def card_html(content):
    esc = html.escape
    parts = [f'<h2 dir="ltr">{esc(content["item"])}</h2>']
    fields = [
        ("معنی", "persian", "rtl"),
        ("تعریف انگلیسی", "definition", "ltr"),
        ("در این بافت", "contextual_meaning", "ltr"),
        ("معنی تحت‌اللفظی", "literal_persian", "rtl"),
        ("Literal interpretation", "literal_english", "ltr"),
        ("تفاوت معنی لفظی و کاربرد", "usage_note", "rtl"),
        ("نقش دستوری", "pos", "ltr"),
        ("CEFR تقریبی", "level", "ltr"),
        ("تلفظ آمریکایی تقریبی", "ipa", "ltr"),
        ("جملهٔ منبع", "source_sentence", "ltr"),
        ("ترجمهٔ جمله", "source_translation", "rtl"),
        ("مثال دیگر", "simple_example", "ltr"),
        ("ترجمهٔ مثال", "example_translation", "rtl"),
    ]
    for title, key, direction in fields:
        value = content.get(key)
        if key == "level" and not value:
            value = "Unknown / طبقه‌بندی‌نشده"
        if value:
            parts.append(f'<p dir="rtl"><b>{esc(title)}</b></p><p dir="{direction}">{esc(str(value))}</p>')
    location = (
        timestamp(content.get("start"))
        if content.get("start") is not None
        else f"بخش {content.get('passage', 0)}"
    )
    parts.append(f'<p dir="rtl">{esc(content["source_title"])} · {esc(location)}</p>')
    if content.get("warnings"):
        parts.append('<p dir="rtl">' + esc(" · ".join(content["warnings"])) + "</p>")
    return "\n".join(parts)


def export_anki(store, target: Path, deck_id=None):
    """UTF-8 TSV: Anki native text import directives; no review-history reinterpretation."""
    target = Path(target)
    temporary = target.with_name(target.name + ".partial")
    rows = store.library(deck_id=deck_id, deduplicate=False)
    categories = {d["id"]: d.get("category") or "" for d in store.decks()}
    grouped = {}
    for row in rows:
        grouped.setdefault(row["id"], []).append(row)
    try:
        with temporary.open("w", encoding="utf-8", newline="") as output:
            output.write(
                "#separator:tab\n#html:true\n#columns:Front\tBack\tSource\tCategory\tCEFR\tVocabCastId\n"
            )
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
