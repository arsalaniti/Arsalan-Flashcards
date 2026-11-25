from __future__ import annotations

import html
import re
from pathlib import Path

from .domain import Segment, UserError

TIME = re.compile(r"(?:(\d{1,3}):)?(\d{2}):(\d{2})[.,](\d{3})")
TIMING = re.compile(r"((?:\d{1,3}:)?\d{2}:\d{2}[.,]\d{3})\s*-->\s*((?:\d{1,3}:)?\d{2}:\d{2}[.,]\d{3})")


def seconds(value):
    match = TIME.fullmatch(value)
    if not match:
        raise ValueError("Invalid subtitle time")
    h, m, s, ms = match.groups()
    if int(m) >= 60 or int(s) >= 60:
        raise UserError("زمان‌بندی زیرنویس نادرست است؛ دقیقه و ثانیه باید کمتر از ۶۰ باشند.")
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def clean(value):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", "", value)).split())


def parse_text(text: str, kind="txt") -> list[Segment]:
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if kind in ("srt", "vtt"):
        segments = []
        blocks = re.split(r"\n\s*\n", text)
        previous = ""
        previous_end = -1.0
        for block in blocks:
            lines = block.splitlines()
            for i, line in enumerate(lines):
                match = TIMING.search(line)
                if not match:
                    continue
                start, end = map(seconds, match.groups())
                if end < start:
                    raise UserError("زمان‌بندی زیرنویس نادرست است.")
                value = clean(" ".join(lines[i + 1 :]))
                # Remove overlapping rolling caption prefixes, preserving actual remaining words.
                words, old = value.split(), previous.split()
                # Similar text at a later time is a real repetition, not a rolling caption.
                for overlap in range(min(len(words), len(old)) if start < previous_end else 0, 0, -1):
                    if words[:overlap] == old[-overlap:]:
                        value = " ".join(words[overlap:])
                        break
                previous = clean(" ".join(lines[i + 1 :]))
                previous_end = end
                if value:
                    segments.append(Segment(value, start, end, origin="subtitle", passage=len(segments) + 1))
                break
        if not segments:
            raise UserError("زیرنویسِ قابل‌خواندن پیدا نشد؛ فرمت SRT یا VTT را بررسی کن.")
        return segments
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paragraphs:
        raise UserError("متن خالی است.")
    return [Segment(p, origin="manual transcript", passage=i + 1) for i, p in enumerate(paragraphs)]


def read_transcript(path: Path):
    try:
        return parse_text(Path(path).read_text(encoding="utf-8-sig"), Path(path).suffix.lower()[1:])
    except UnicodeError as exc:
        raise UserError("متن را با کدگذاری UTF-8 ذخیره کن و دوباره وارد کن.") from exc
    except OSError as exc:
        raise UserError("فایل متن پیدا نشد یا قابل‌خواندن نیست.") from exc
