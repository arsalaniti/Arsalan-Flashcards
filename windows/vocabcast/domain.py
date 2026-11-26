from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
ANSWER_PENDING = "معنی فارسی در این بافت نیازمند تکمیل است."
ANSWER_SUGGESTED = "معنی پیشنهادیِ ماشینی است؛ با جملهٔ منبع تطبیق بده."
SOURCE_TRANSLATION_PENDING = "ترجمهٔ قابل‌استفادهٔ جملهٔ منبع آماده نیست."


class UserError(Exception):
    """A safe, nontechnical error which may be displayed directly."""


class Cancelled(UserError):
    def __init__(self) -> None:
        super().__init__("پردازش متوقف شد. مرحله‌های کامل‌شده برای ادامه محفوظ‌اند.")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def timestamp(value: float | None) -> str:
    if value is None:
        return "مکان در متن"
    seconds = max(0, int(value))
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def qualifies(level: str | None, minimum: str, include_unknown: bool) -> bool:
    if minimum not in LEVELS:
        raise ValueError("Invalid CEFR minimum")
    return include_unknown if level not in LEVELS else LEVELS.index(level) >= LEVELS.index(minimum)


@dataclass
class Segment:
    text: str
    start: float | None = None
    end: float | None = None
    confidence: float | None = None
    origin: str = "transcript"
    passage: int = 0


@dataclass
class Candidate:
    item: str
    sense_id: str
    pos: str
    level: str | None
    definition: str
    sentence: str
    start: float | None
    passage: int
    frequency: int = 1
    forms: list[str] = field(default_factory=list)
    timestamps: list[float] = field(default_factory=list)
    ambiguous: bool = False
    selected: bool = True
    classification: str = "Unknown"
    warnings: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        raw = f"{self.item.casefold()}|{self.pos}|{self.sense_id}"
        return hashlib.sha256(raw.encode()).hexdigest()

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CardContent:
    item: str
    persian: str
    definition: str
    contextual_meaning: str
    pos: str
    level: str | None
    source_sentence: str
    source_translation: str
    simple_example: str
    example_translation: str
    source_title: str
    start: float | None = None
    passage: int = 0
    ipa: str = ""
    literal_persian: str = ""
    literal_english: str = ""
    pronunciation: str = "Windows / Qt American-English voice, when installed"
    warnings: list[str] = field(default_factory=list)
    provenance: list[str] = field(default_factory=list)
    usage_note: str = ""
    generation_signature: str = ""
    answer_status: str = ""
    sentence_translation_status: str = ""
    example_translation_status: str = ""
    etymology: str = ""
    morphology: list[dict[str, str]] = field(default_factory=list)
    morphology_note: list[str] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)
    example_translations: dict[str, str] = field(default_factory=dict)
    synonyms: list[str] = field(default_factory=list)
    antonyms: list[str] = field(default_factory=list)
    compounds: list[str] = field(default_factory=list)
    verse: dict[str, str] = field(default_factory=dict)

    def validate(self, candidate: Candidate) -> None:
        required = (
            self.item,
            self.persian,
            self.definition,
            self.contextual_meaning,
            self.source_sentence,
            self.source_translation,
            self.simple_example,
            self.example_translation,
        )
        if self.answer_status not in ("", "dictionary", "suggested", "manual", "pending"):
            raise ValueError("Invalid answer status")
        if not self.answer_status and not all(isinstance(v, str) and v.strip() for v in required):
            raise UserError("اطلاعات دوزبانهٔ این واژه کامل نیست؛ کارت ناقص ذخیره نشد.")
        if self.answer_status and (bool(self.persian.strip()) != (self.answer_status != "pending")):
            raise UserError("وضعیت پاسخ و معنی فارسی کارت با هم همخوان نیستند.")
        if self.persian.strip() and not self.contextual_meaning.strip():
            raise UserError("برای این کارت معنی در بافت را هم وارد کن.")
        if (
            self.source_sentence != candidate.sentence
            or self.start != candidate.start
            or self.passage != candidate.passage
        ):
            raise ValueError("Source provenance mismatch")
        if self.item != candidate.item or self.level != candidate.level or self.pos != candidate.pos:
            raise ValueError("Candidate identity mismatch")
        if not set(self.example_translations).issubset(set(self.examples) - {self.simple_example}):
            raise ValueError("Translation does not match an additional example")
        for value in (self.persian, self.source_translation, self.example_translation, *self.example_translations.values()):
            if value and not any(
                "\u0600" <= c <= "\u06ff" and unicodedata.category(c).startswith("L") for c in value
            ):
                raise UserError("معنی و ترجمهٔ هر دو جمله باید متن فارسی داشته باشند؛ در پیش‌نمایش اصلاح کن.")

    def to_dict(self) -> dict:
        return asdict(self)


def merge_candidates(rows):
    """Merge only explicitly equal item/POS/sense identities; retain every context and edit anchor."""
    merged = {}
    for candidate in rows:
        candidate.extra.setdefault("origin_keys", [candidate.key])
        if candidate.key not in merged:
            merged[candidate.key] = candidate
            continue
        old = merged[candidate.key]
        old.frequency += candidate.frequency
        old.selected = old.selected or candidate.selected
        old.forms = list(dict.fromkeys(old.forms + candidate.forms))
        old.timestamps += candidate.timestamps
        old.warnings = list(dict.fromkeys(old.warnings + candidate.warnings))
        old.extra["origin_keys"] = list(
            dict.fromkeys(old.extra.get("origin_keys", []) + candidate.extra.get("origin_keys", []))
        )
        contexts = old.extra.setdefault("contexts", [])
        for context in candidate.extra.get("contexts", []):
            if context not in contexts:
                contexts.append(context)
    return list(merged.values())


def generation_signature(candidate, title):
    payload = {"candidate": candidate.to_dict(), "title": title, "enrichment_version": 5}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
