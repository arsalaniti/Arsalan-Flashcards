"""Pinned public model preparation and sense-preserving machine translation."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import unicodedata
from collections import OrderedDict
from pathlib import Path

from .domain import Cancelled, UserError
from .lexical_evidence import persian_key
from .models import check_cancel

HPLT_NAME = "HPLT / OPUS English–Persian (local, int8)"
M2M_NAME = "M2M100 418M (local, int8)"
PERSIAN_SPELLING = str.maketrans({
    "ي": "ی", "ى": "ی", "ك": "ک", "أ": "ا", "إ": "ا", "ؤ": "و", "\u200c": "", "\u0640": "",
})


def clean_persian(text):
    text = text.translate(str.maketrans("يكى", "یکی"))
    return re.sub(r"[ \t\u00a0]+", " ", text).strip()


def persian_phrase_text(text):
    """Normalize spelling and punctuation while keeping lexical word boundaries."""
    text = unicodedata.normalize("NFKC", text).translate(PERSIAN_SPELLING)
    text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
    return " " + " ".join(re.findall(r"[^\W_]+", text)) + " "


def has_persian_phrase(text, alternatives):
    return any(persian_phrase_text(phrase) in text for phrase in alternatives)


class LocalTranslator:
    """CPU inference with a bounded cache; no content is transmitted."""

    name = M2M_NAME

    def __init__(self, model_path: Path, threads=2, *, hplt=False):
        import ctranslate2
        import sentencepiece

        self.hplt = hplt
        if hplt:
            self.name = HPLT_NAME
            token_file = model_path / "model.en-fa.spm"
            core = prepare_hplt(model_path)
        else:
            token_file = model_path / "sentencepiece.bpe.model"
            core = model_path
        self.tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(token_file))
        self.engine = ctranslate2.Translator(
            str(core), device="cpu", compute_type="int8", inter_threads=1, intra_threads=threads
        )
        self.cache = OrderedDict()

    def translate(self, text, *, cancel=None):
        text = text.strip()
        if not text:
            return ""
        if text in self.cache:
            self.cache.move_to_end(text)
            return self.cache[text]
        check_cancel(cancel)
        # SentencePiece piece chunks bound inference memory for unexpectedly long captions.
        parts = self.tokenizer.encode(text, out_type=str)
        translations = []
        for offset in range(0, len(parts), 384):
            check_cancel(cancel)
            source = parts[offset:offset + 384]
            options = {}
            if not self.hplt:
                source = ["__en__", *source, "</s>"]
                options["target_prefix"] = [["__fa__"]]
            results = self.engine.translate_batch(
                [source], beam_size=4, max_input_length=512, max_decoding_length=512,
                repetition_penalty=1.1, **options,
            )
            output = [t for t in results[0].hypotheses[0] if t not in ("__fa__", "</s>", "<s>", "<pad>")]
            translated = clean_persian(self.tokenizer.decode(output))
            if not persian_key(translated):
                raise UserError("مدل برای این متن ترجمهٔ فارسی قابل‌قبولی نداد؛ متن را در پیش‌نمایش اصلاح کن.")
            translations.append(translated)
        result = " ".join(translations)
        self.cache[text] = result
        if len(self.cache) > 512:
            self.cache.popitem(last=False)
        return result


def prepare_hplt(folder: Path):
    """Convert the verified public Marian weights locally, once per runtime version."""
    import ctranslate2
    import sentencepiece
    from ctranslate2.converters import MarianConverter
    from ctranslate2.converters.marian import load_vocab

    status = (folder / "verified.json").read_text(encoding="utf8")
    signature = ctranslate2.__version__ + "\n" + status
    target = folder / ("ct2-" + ctranslate2.__version__)
    marker = target / "source.txt"
    if (target / "model.bin").is_file() and marker.is_file() and marker.read_text(encoding="utf8") == signature:
        return target
    if shutil.disk_usage(folder).free < 120 * 1024**2:
        raise UserError("برای آماده‌سازی مدل تخصصی، پس از دانلود ۱۲۰ مگابایت فضای خالی لازم است.")
    with tempfile.TemporaryDirectory(prefix="ct2-work-", dir=folder) as temp:
        stage = Path(temp)
        tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(folder / "model.en-fa.spm"))
        pieces = [tokenizer.id_to_piece(i) for i in range(tokenizer.get_piece_size())]
        vocabulary = stage / "vocab.yml"
        vocabulary.write_text("".join(
            f"{json.dumps(piece, ensure_ascii=False)}: {i}\n" for i, piece in enumerate(pieces)
        ), encoding="utf8")
        if load_vocab(vocabulary) != pieces:
            raise UserError("واژگان مدل تخصصی با نسخهٔ دریافت‌شده همخوان نیست.")
        converted = stage / "model"
        MarianConverter(str(folder / "model.npz.best-chrf.npz"), [str(vocabulary)]).convert(
            str(converted), quantization="int8"
        )
        (converted / marker.name).write_text(signature, encoding="utf8")
        if target.exists():
            shutil.rmtree(target)
        converted.rename(target)
    return target


class ContextTranslation:
    def __init__(self, lexicon, engines=()):
        self.lexicon = lexicon
        self.engines = list(engines)

    def rule_for(self, candidate):
        rule = self.lexicon.context_glossary.get(candidate.item)
        if not rule or candidate.extra.get("manual", {}).get("definition"):
            return {}
        editorial_id = candidate.extra.get("editorial_id")
        rule = rule.get("editorial_rules", {}).get(editorial_id, rule)
        if rule.get("editorial_id") and rule["editorial_id"] != editorial_id:
            return {}
        if rule.get("require") and not (self.lexicon.context_words(candidate.sentence) & set(rule["require"])):
            return {}
        if rule.get("patterns") and not any(re.search(pattern, candidate.sentence, re.I)
                                             for pattern in rule["patterns"]):
            return {}
        if any(re.search(pattern, candidate.sentence, re.I) for pattern in rule.get("excludes", ())):
            return {}
        return rule

    def preserve_sense(self, text, rule):
        for pattern, replacement in rule.get("pattern_replacements", {}).items():
            revised, count = re.subn(pattern, replacement, text, count=1, flags=re.I)
            if count:
                return revised
        replacements = rule.get("replacements", {})
        if not replacements:
            return text
        pattern = r"(?<!\w)(?:" + "|".join(
            re.escape(a) for a in sorted(replacements, key=len, reverse=True)
        ) + r")(?!\w)"

        def replacement(match):
            value = replacements[match[0].lower()]
            return value[0].upper() + value[1:] if match[0][0].isupper() else value

        return re.sub(pattern, replacement, text, flags=re.I, count=1)

    def acceptable(self, original, translation, rule):
        phrase_text = persian_phrase_text(translation)
        anchors = rule.get("anchors", ())
        if anchors and not has_persian_phrase(phrase_text, anchors):
            return False
        checks = rule.get("translation_checks", ())
        for check in checks:
            if re.search(check["source"], original.replace("’", "'"), re.I) and (
                any(not has_persian_phrase(phrase_text, group) for group in check.get("require", ()))
                or has_persian_phrase(phrase_text, check.get("forbid", ()))
            ):
                return False
        return True

    def translate(self, text, *, rule=None, cancel=None):
        if not text or not self.engines:
            return "", "", False
        rule = rule or {}
        variants = (
            text, self.preserve_sense(text, rule),
            *(self.preserve_sense(text, {"replacements": choices}) for choices in rule.get("alternatives", ())),
        )
        for sentence in dict.fromkeys(variants):
            for engine in self.engines:
                check_cancel(cancel)
                try:
                    value = engine.translate(sentence, cancel=cancel)
                except Cancelled:
                    raise
                except (UserError, RuntimeError):
                    continue
                if not persian_key(value):
                    continue
                patched = value
                for repair in rule.get("translation_repairs", ()):
                    if re.search(repair["source"], text, re.I):
                        patched = re.sub(repair["target"], repair["replace"], patched, count=1)
                if not self.acceptable(text, patched, rule):
                    continue
                name = getattr(engine, "name", "local machine translation")
                if sentence != text:
                    name += " · controlled English paraphrase"
                if patched != value:
                    name += " · contextual terminology correction"
                return patched, name, True
        return "", "", False
