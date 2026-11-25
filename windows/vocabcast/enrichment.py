from __future__ import annotations

import re
from collections import OrderedDict
from pathlib import Path

from .domain import Candidate, CardContent, UserError
from .lexicon import Lexicon
from .models import check_cancel


class LocalTranslator:
    """M2M100 with CTranslate2 int8. Uses only an already-installed local model.

    SentencePiece tokens plus __en__/__fa__ follow the upstream Fairseq M2M100
    input/output contract. The pinned CT2 conversion uses shared_vocabulary.txt.
    """

    def __init__(self, model_path: Path, threads=2):
        import ctranslate2
        import sentencepiece

        self.tokenizer = sentencepiece.SentencePieceProcessor(
            model_file=str(model_path / "sentencepiece.bpe.model")
        )
        self.engine = ctranslate2.Translator(
            str(model_path), device="cpu", compute_type="int8", inter_threads=1, intra_threads=threads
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
        # No silent truncation. Split long source passages at sentence/token boundaries.
        parts = self.tokenizer.encode(text, out_type=str)
        translations = []
        for offset in range(0, len(parts), 384):
            check_cancel(cancel)
            source = ["__en__", *parts[offset : offset + 384], "</s>"]
            results = self.engine.translate_batch(
                [source],
                target_prefix=[["__fa__"]],
                beam_size=4,
                max_input_length=512,
                max_decoding_length=512,
                repetition_penalty=1.1,
            )
            output = results[0].hypotheses[0]
            output = [t for t in output if t not in ("__fa__", "</s>", "<s>", "<pad>")]
            translated = self.tokenizer.decode(output).strip()
            if not translated or not re.search(r"[\u0600-\u06ff]", translated):
                raise UserError("مدل برای این متن ترجمهٔ فارسی قابل‌قبولی نداد؛ متن را در پیش‌نمایش اصلاح کن.")
            translations.append(translated)
        result = " ".join(translations)
        self.cache[text] = result
        if len(self.cache) > 512:
            self.cache.popitem(last=False)
        return result


class Enricher:
    def __init__(self, lexicon: Lexicon, translator: LocalTranslator | None = None):
        self.lexicon = lexicon
        self.translator = translator

    def generate(self, candidate: Candidate, title: str, *, cancel=None):
        check_cancel(cancel)
        manual = candidate.extra.get("manual", {})
        curated = self.lexicon.editorial_for(candidate)
        definition = manual.get("definition") or candidate.definition
        if definition != candidate.definition:
            curated = {}
        if not definition:
            raise UserError(
                f"برای «{candidate.item}» تعریف پیدا نشد. در پیش‌نمایش تعریف و معنی را وارد کن یا واژه را کنار بگذار."
            )

        origins = []
        used_model = False

        def translated(text, field, fallback=""):
            nonlocal used_model
            if manual.get(field):
                origins.append(field + ": user-reviewed text")
                return manual[field]
            if fallback:
                origins.append(field + ": VocabCast editorial bilingual entry")
                return fallback
            if self.translator:
                used_model = True
                origins.append(field + ": local M2M100 418M translation")
                return self.translator.translate(text, cancel=cancel)
            raise UserError(
                "برای معنی‌ها و ترجمهٔ جمله‌ها مدل فارسی را از تنظیمات دانلود کن، یا فیلدهای فارسی را در پیش‌نمایش بنویس."
            )

        persian = translated(definition, "persian", curated.get("persian", ""))
        source_translation = translated(candidate.sentence, "source_translation")
        simple = (
            manual.get("simple_example")
            or curated.get("example")
            or candidate.extra.get("dictionary_example", "")
        )
        warnings = list(candidate.warnings)
        if not simple:
            raise UserError(
                f"برای «{candidate.item}» مثال مستقلِ قابل اتکا موجود نیست. در پیش‌نمایش مثال و ترجمه را اضافه کن یا واژه را کنار بگذار."
            )
        # An edited English example must never retain the translation of a different editorial example.
        example_fa = curated.get("example_fa", "") if simple == curated.get("example") else ""
        example_translation = translated(simple, "example_translation", example_fa) if simple else ""
        literal_en = manual.get("literal_english") or curated.get("literal_en", "")
        literal_fa = manual.get("literal_persian") or curated.get("literal_fa", "")
        if used_model:
            warnings.append("ترجمهٔ فارسی ماشینی و محلی است؛ به‌ویژه برای اصطلاح‌ها و متن تخصصی بازبینی کن.")
        if not manual.get("contextual_meaning"):
            warnings.append("معنی در بافت، پیشنهاد لغت‌نامه‌ای است؛ با جملهٔ واقعی منبع تطبیق بده.")
        content = CardContent(
            item=candidate.item,
            persian=persian,
            definition=definition,
            contextual_meaning=manual.get("contextual_meaning") or definition,
            pos=candidate.pos,
            level=candidate.level,
            source_sentence=candidate.sentence,
            source_translation=source_translation,
            simple_example=simple,
            example_translation=example_translation,
            source_title=title,
            start=candidate.start,
            passage=candidate.passage,
            ipa=self.lexicon.ipa(candidate.item),
            literal_english=literal_en,
            literal_persian=literal_fa,
            usage_note=curated.get("usage_note", ""),
            warnings=warnings,
            provenance=[
                candidate.classification,
                "Princeton WordNet 3.0; approximate context overlap disambiguation",
                "CMU Pronouncing Dictionary: broad American IPA conversion",
                *origins,
            ],
        )
        content.validate(candidate)
        return content
