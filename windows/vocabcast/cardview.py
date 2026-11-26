"""Safe bilingual detail and structure panels shared by desktop cards and Anki."""
from __future__ import annotations

from html import escape

from .domain import timestamp
from .localization import direction, language, tr


def paragraph(value, flow):
    text = escape(str(value)).replace("\n", "<br>")
    return f'<p dir="{flow}">{text}</p>'


def section(title, value, flow, *, label_flow=None):
    if not value:
        return ""
    heading = label_flow or direction()
    return f'<p dir="{heading}"><b>{escape(tr(title))}</b></p>{paragraph(value, flow)}'


def quick_answer(content):
    return content.get("persian", "").split("؛", 1)[0]


def morphology_html(content):
    parts = [f'<h2 dir="ltr">{escape(content["item"])}</h2>']
    parts.append(section("اجزای تأییدشده", " + ".join(part["part"] for part in content.get("morphology", [])), "ltr"))
    english = language() == "en"
    key = "meaning_en" if english else "meaning_fa"
    for part in content.get("morphology", []):
        parts.append(section(part["part"], part.get(key), "ltr" if english else "rtl", label_flow="ltr"))
    note = content.get("morphology_note", [])
    if len(note) == 2:
        parts.append(paragraph(note[int(english)], direction()))
    parts.append(section("ریشه‌شناسی", content.get("etymology"), "ltr"))
    if not content.get("morphology") and not content.get("etymology"):
        parts.append(paragraph(tr("ساخت یا ریشهٔ قابل استناد برای این مدخل ثبت نشده است."), direction()))
    parts.append(paragraph(tr(
        "هر حرف آغازین یا پایانی وند نیست. ممکن است بخشی از ریشه یا یک استثنا باشد."
    ), direction()))
    return "\n".join(parts)


def card_html(content):
    parts = [f'<h2 dir="ltr">{escape(content["item"])}</h2>']
    source_translation = ("ترجمهٔ پیشنهادی جملهٔ منبع" if content.get("sentence_translation_status") == "suggested"
                          else "ترجمهٔ فارسی جملهٔ منبع")
    details = [
        ("سطح تقریبی CEFR", content.get("level") or tr("نامشخص"), "ltr"),
        ("معنی فارسی در این منبع", content.get("persian") or tr("نیاز به تکمیل معنی"), "rtl"),
        ("در این بافت", content.get("contextual_meaning"), "auto"),
        ("جملهٔ واقعی منبع", content.get("source_sentence"), "ltr"),
        (source_translation, content.get("source_translation"), "rtl"),
        ("تعریف انگلیسی", content.get("definition"), "ltr"),
        ("نقش دستوری", content.get("pos"), "ltr"),
        ("تلفظ نوشتاری IPA", content.get("ipa"), "ltr"),
        ("معنی لفظی", content.get("literal_persian"), "rtl"),
        ("توضیح لفظی انگلیسی", content.get("literal_english"), "ltr"),
        ("توضیح کاربرد", content.get("usage_note"), "rtl"),
        ("ریشه‌شناسی", content.get("etymology"), "ltr"),
        ("ساخت واژه", " + ".join(part["part"] for part in content.get("morphology", [])), "ltr"),
        ("مترادف‌ها", ", ".join(content.get("synonyms", [])), "ltr"),
        ("متضادها", ", ".join(content.get("antonyms", [])), "ltr"),
        ("ترکیبات مرتبط", ", ".join(content.get("compounds", [])), "ltr"),
    ]
    if details[2][1] == details[1][1]:
        details.pop(2)
    parts.extend(section(title, value, flow) for title, value, flow in details)
    examples = content.get("examples") or [content.get("simple_example")]
    if any(examples):
        parts.append(f'<p dir="{direction()}"><b>{escape(tr("مثال‌های دیگر"))}</b></p>')
        for example in filter(None, examples):
            parts.append(paragraph(example, "ltr"))
            if example == content.get("simple_example") and content.get("example_translation"):
                if content.get("example_translation_status") == "suggested":
                    parts.append(section("ترجمهٔ پیشنهادی مثال", content["example_translation"], "rtl"))
                else:
                    parts.append(paragraph(content["example_translation"], "rtl"))
            elif translation := content.get("example_translations", {}).get(example):
                parts.append(paragraph(translation, "rtl"))
    verse = content.get("verse") or {}
    if verse.get("text"):
        parts.append(section("شاهد شعری", verse["text"], "ltr"))
        parts.append(paragraph(" · ".join(filter(None, (
            verse.get("author"), verse.get("title"), verse.get("url")
        ))), "ltr"))
    location = (timestamp(content["start"]) if content.get("start") is not None
                else tr("بخش {number}", number=content.get("passage", 0)))
    parts.append(section("منبع", f'{content["source_title"]} · {location}', "auto"))
    if content.get("warnings"):
        parts.append(paragraph(" · ".join(tr(warning) for warning in content["warnings"]), direction()))
    if content.get("provenance"):
        parts.append(section("مآخذ واژه‌نامه", "\n".join(content["provenance"]), "auto"))
    return "\n".join(parts)
