"""Small catalog boundary; missing translations deliberately fall back to Persian.

Add a UTF-8 JSON map in assets/locales/<language>.json. Keys are the original
Persian UI messages or stable product keys. A future complete English UI must
translate all messages, including dynamic errors; that feature is not claimed here.
"""

from __future__ import annotations

import json

from .config import ASSETS

_catalog = {}
_language = "fa"


def set_language(language="fa"):
    global _catalog, _language
    if language not in ("fa", "en"):
        raise ValueError("Unsupported interface language")
    path = ASSETS / "locales" / f"{language}.json"
    _catalog = json.loads(path.read_text(encoding="utf8")) if path.is_file() else {}
    _language = language


def tr(message: str) -> str:
    return _catalog.get(message, message)


def direction():
    return "rtl" if _language == "fa" else "ltr"
