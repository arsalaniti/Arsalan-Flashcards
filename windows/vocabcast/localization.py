"""Persistent interface catalog and direction. Card content retains its original languages."""
from __future__ import annotations

import json
import re
from functools import lru_cache

from .config import ASSETS

_language = "fa"


@lru_cache(maxsize=2)
def catalog(language):
    path = ASSETS / "locales" / f"{language}.json"
    return json.loads(path.read_text(encoding="utf8"))


def set_language(language="fa"):
    global _language
    if language not in ("fa", "en"):
        raise ValueError("Unsupported interface language")
    _language = language


def language():
    return _language


def tr(message: str, **fields) -> str:
    translated = catalog(_language).get(message, message)
    if _language == "en" and translated == message:
        for template, expression in dynamic_messages():
            match = expression.fullmatch(message)
            if match:
                return template.format(*match.groups())
    return translated.format(**fields) if fields else translated


@lru_cache(maxsize=1)
def dynamic_messages():
    return [
        ("Building card {} of {} — {}", re.compile(r"ساخت کارت (\d+) از (\d+) — (.+)")),
        ("Analyzing vocabulary — section {} of {}", re.compile(r"تحلیل واژه‌ها — بخش (\d+) از (\d+)")),
        ("Transcribing — minute {}", re.compile(r"تبدیل گفتار به متن — دقیقهٔ (\d+)")),
        ("Downloading {} — {} / {} MB", re.compile(r"دانلود (.+) — (\d+) / (\d+) MB")),
    ]


def direction():
    return "rtl" if _language == "fa" else "ltr"


def font_scale(value):
    try:
        return min(150, max(90, int(value)))
    except (TypeError, ValueError):
        return 100


def stylesheet(scale=100):
    scale = font_scale(scale) / 100
    theme = (ASSETS / "theme.qss").read_text(encoding="utf8")
    return re.sub(r"(font-size:\s*)(\d+)px", lambda m: f"{m[1]}{round(int(m[2]) * scale)}px", theme)
