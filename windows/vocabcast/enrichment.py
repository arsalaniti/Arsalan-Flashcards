from __future__ import annotations

from .domain import ANSWER_PENDING, ANSWER_SUGGESTED, SOURCE_TRANSLATION_PENDING, Candidate, CardContent, UserError
from .lexicon import Lexicon
from .models import check_cancel
from .lexical_evidence import LexicalEvidence, persian_key, unique
from .translation import ContextTranslation, LocalTranslator as LocalTranslator


class Enricher:
    def __init__(self, lexicon: Lexicon, translator: LocalTranslator | None = None):
        self.lexicon = lexicon
        self.translator = translator
        self.evidence = LexicalEvidence(lexicon)
        self.context = ContextTranslation(lexicon, [translator] if translator else ())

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

    def preview_meaning(self, candidate):
        manual = candidate.extra.get("manual", {}).get("persian")
        rule = self.context.rule_for(candidate)
        editorial = self.lexicon.editorial_for(candidate)
        if manual or rule.get("answer") or (editorial and not candidate.ambiguous):
            return manual or rule.get("answer") or editorial.get("persian", "")
        if candidate.ambiguous or candidate.extra.get("manual", {}).get("definition"):
            return ""
        entries = self.evidence.wiktionary.get(candidate.item, ())
        from .lexical_evidence import POS

        match = [e for e in entries if POS.get(e["pos"], e["pos"]) == candidate.pos]
        _, sense = self.evidence.dictionary_sense(candidate, candidate.definition, match)
        return "، ".join(sense.get("fa", [])[:2])

    def generate_batch(self, candidate, title, *, cancel=None):
        """Save all candidates; uncertain answers stay marked outside the review queue."""
        check_cancel(cancel)
        manual = candidate.extra.get("manual", {})
        curated = self.lexicon.editorial_for(candidate)
        rule = self.context.rule_for(candidate)
        definition = manual.get("definition") or rule.get("definition") or candidate.definition
        lexical = self.evidence.describe(candidate, definition, editorial=curated)
        answer = manual.get("persian") or rule.get("answer") or (
            curated.get("persian", "") if not candidate.ambiguous else ""
        )
        additional_examples = manual.get("simple_example", ""), *rule.get("examples", ()), curated.get("example", "")
        # Real examples of the same sense already found in the source are useful fallbacks.
        examples = unique(example for example in (
            *additional_examples, *lexical["examples"],
            *(entry["sentence"] for entry in candidate.extra.get("contexts", ()) if not candidate.ambiguous),
        ) if example != candidate.sentence)[:5]
        provenance = [candidate.classification, "Princeton WordNet 3.0", *lexical["sources"]]
        answer_status = "dictionary" if answer else "pending"
        if manual.get("persian"):
            answer_status = "manual"
            provenance.append("Persian answer: user-reviewed text")
        elif answer:
            provenance.append("Persian answer: VocabCast contextual glossary")
        elif not candidate.ambiguous and not manual.get("definition") and lexical["persian"]:
            answer = "، ".join(lexical["persian"][:2])
            answer_status = "dictionary"
            provenance.append("Persian answer: sense-linked Wiktionary equivalents")
        elif definition and not candidate.ambiguous:
            answer, provider, _ = self.context.translate(definition, cancel=cancel)
            if answer:
                answer_status = "suggested"
                provenance.append("Persian answer: " + provider)

        references = dict(rule.get("example_translations", {}))
        if curated.get("example") and curated.get("example_fa"):
            references[curated["example"]] = curated["example_fa"]
        sentence_fa = manual.get("source_translation") or ""
        translation_status = "manual" if sentence_fa else "pending"
        if not sentence_fa and candidate.sentence in references:
            sentence_fa = references[candidate.sentence]
            translation_status = "reference"
            provenance.append("Source sentence: matching VocabCast bilingual example")
        elif not sentence_fa:
            sentence_fa, provider, accepted = self.context.translate(candidate.sentence, rule=rule, cancel=cancel)
            if accepted:
                translation_status = "suggested"
                provenance.append("Source sentence: " + provider)

        simple = next(iter(examples), "")
        example_fa = manual.get("example_translation", "") if simple == manual.get("simple_example") else ""
        example_status = "manual" if example_fa else ""
        if not example_fa and simple in references:
            example_fa, example_status = references[simple], "reference"
        elif simple and not example_fa and not candidate.ambiguous:
            example_fa, provider, accepted = self.context.translate(simple, rule=rule, cancel=cancel)
            if accepted:
                example_status = "suggested"
                provenance.append("Additional example: " + provider)
        extra_translations = {example: references[example] for example in examples[1:] if example in references}
        warnings = list(candidate.warnings)
        if answer_status == "suggested":
            warnings.append(ANSWER_SUGGESTED)
        if answer_status == "pending":
            warnings.append(ANSWER_PENDING)
        if translation_status == "pending":
            warnings.append(SOURCE_TRANSLATION_PENDING)
        content = CardContent(
            item=candidate.item, persian=answer, definition=definition,
            contextual_meaning=manual.get("contextual_meaning") or answer,
            pos=candidate.pos, level=candidate.level, source_sentence=candidate.sentence,
            source_translation=sentence_fa, simple_example=simple, example_translation=example_fa,
            source_title=title, start=candidate.start, passage=candidate.passage, ipa=lexical["ipa"],
            literal_english=manual.get("literal_english") or curated.get("literal_en", ""),
            literal_persian=manual.get("literal_persian") or curated.get("literal_fa", ""),
            usage_note=curated.get("usage_note", ""), warnings=list(dict.fromkeys(warnings)),
            provenance=list(dict.fromkeys(provenance)),
            answer_status=answer_status, sentence_translation_status=translation_status,
            example_translation_status=example_status, example_translations=extra_translations,
            etymology=lexical["etymology"], morphology=lexical["morphology"],
            morphology_note=lexical["morphology_note"], examples=examples, verse=lexical["verse"],
            synonyms=unique([*rule.get("synonyms", ()), *lexical["synonyms"]])[:8],
            antonyms=unique([*rule.get("antonyms", ()), *lexical["antonyms"]])[:8],
            compounds=lexical["compounds"],
        )
        # Validation still ties the saved source and sense to the analyzed candidate.
        if answer and not persian_key(answer):
            raise UserError("برای معنی فارسی باید متن فارسی وارد شود.")
        content.validate(candidate)
        return content
