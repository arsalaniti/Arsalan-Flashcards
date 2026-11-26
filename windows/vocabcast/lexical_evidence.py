"""Sense-linked evidence from separate lexical datasets; never uses spelling-only Persian lookup."""
from __future__ import annotations

import gzip
import json
import re
from collections import defaultdict
from functools import cached_property

from .config import ASSETS
from .lexicon import POS_CODES, STOP, tokens

POS = {"noun": "noun", "verb": "verb", "adj": "adjective", "adv": "adverb"}
GLUE = STOP | {
    "one", "someone", "something", "some", "which", "who", "used", "using", "way", "having",
    "any", "all", "can", "do", "does", "make", "have", "often", "usually", "form", "being",
}


def unique(values):
    return list(dict.fromkeys(value for value in values if value))


def words_are_compound(item, text):
    return (" " in text or "-" in text) and any(part in tokens(text) for part in item.split())


def persian_key(text):
    return re.sub(r"[^\u0621-\u063a\u0641-\u064a\u067e\u0686\u0698\u06a9\u06af\u06cc]", "",
                  text.replace("ي", "ی").replace("ك", "ک"))


class LexicalEvidence:
    def __init__(self, lexicon):
        self.lexicon = lexicon

    @cached_property
    def wiktionary(self):
        with gzip.open(ASSETS / "wiktionary-cefr.json.gz", "rt", encoding="utf8") as file:
            return json.load(file)

    @cached_property
    def persian_wordnet(self):
        result = defaultdict(list)
        with gzip.open(ASSETS / "persian-wordnet.tab.gz", "rt", encoding="utf8") as file:
            for line in file:
                fields = line.rstrip("\n").split("\t")
                if len(fields) == 3 and fields[1] == "lemma":
                    result[fields[0]].append(fields[2])
        return result

    @cached_property
    def structure(self):
        return json.loads((ASSETS / "word-structure.json").read_text(encoding="utf8"))

    def synset(self, candidate):
        if candidate.ambiguous:
            return None
        code = POS_CODES.get(candidate.pos)
        return next(
            (s for s in self.lexicon.senses(candidate.item, code) if s.name() == candidate.sense_id), None
        )

    def _terms(self, text, item):
        return self.lexicon.context_words(text) - GLUE - set(tokens(item))

    def dictionary_sense(self, candidate, definition, entries):
        if candidate.ambiguous:
            return {}, {}
        expected = self._terms(definition, candidate.item)
        context = self._terms(candidate.sentence, candidate.item)
        scored = []
        for entry in entries:
            for sense in entry["senses"]:
                terms = self._terms(sense["gloss"], candidate.item)
                matches = len(terms & expected)
                similarity = matches / max(1, min(len(terms), len(expected)))
                context_hits = len(terms & context)
                exact = bool(expected and terms == expected)
                # Context cannot compensate for a disagreeing sense gloss, except when
                # the only sense has the matching POS and the same concrete context.
                if exact or (matches >= 2 and similarity >= 0.45) or (
                    matches == 1 and similarity == 1 and context_hits >= 1
                ):
                    scored.append((4 * exact + similarity * 3 + min(context_hits, 3) * .3, entry, sense))
        scored.sort(key=lambda hit: hit[0], reverse=True)
        if scored and (len(scored) == 1 or scored[0][0] - scored[1][0] >= .38):
            return scored[0][1:]
        return {}, {}

    def describe(self, candidate, definition, *, editorial=None):
        item = candidate.item
        entries = [r for r in self.wiktionary.get(item, ())
                   if POS.get(r["pos"], r["pos"]) == candidate.pos]
        if candidate.pos in ("expression", "collocation"):
            entries = self.wiktionary.get(item, ())
        match, sense = self.dictionary_sense(candidate, definition, entries)
        synset = self.synset(candidate)
        synonyms = list(sense.get("synonyms", ()))
        antonyms = list(sense.get("antonyms", ()))
        compounds = list(sense.get("compounds", ()))
        if synset and (not editorial or candidate.extra.get("editorial_id")):
            synonyms.extend(s.replace("_", " ") for s in synset.lemma_names())
            antonyms.extend(
                a.name().replace("_", " ") for lemma in synset.lemmas() for a in lemma.antonyms()
            )
            compounds.extend(s for s in synonyms if words_are_compound(item, s))
        # Headword-level details are safe when only one etymological record applies.
        head = match or (entries[0] if len(entries) == 1 else {})
        compounds.extend(head.get("compounds", ()))
        components = self.structure["words"].get(item) or head.get("components", [])
        morphology = []
        for part in components:
            meaning = self.structure["parts"].get(part, [])
            morphology.append({
                "part": part, "meaning_fa": meaning[0] if meaning else "",
                "meaning_en": meaning[1] if meaning else "",
            })
        persian = list(sense.get("fa", ()))
        aligned = []
        if synset:
            offset = f"{synset.offset():08d}-{synset.pos().replace('s', 'a')}"
            aligned = self.persian_wordnet.get(offset, [])
        # OMW alignment is noisy. It can corroborate and rank a Wiktionary
        # equivalent, but cannot turn a guessed or conflicting gloss into an answer.
        aligned_keys = {persian_key(t) for t in aligned}
        persian.sort(key=lambda text: persian_key(text) not in aligned_keys)
        sources = []
        if head or sense:
            sources.append(
                f"English Wiktionary contributors · {item} · CC BY-SA 4.0 · "
                f"https://en.wiktionary.org/wiki/{item.replace(' ', '_')}#English"
            )
        if any(persian_key(term) in aligned_keys for term in persian):
            sources.append("Persian WordNet · Montazery & Faili (2010) · aligned English sense")
        examples = list(sense.get("examples", ()))
        if synset and (not editorial or candidate.extra.get("editorial_id")):
            examples += self.lexicon.examples_for(synset, item)
        return {
            "persian": persian,
            "ipa": head.get("ipa", "") or self.lexicon.ipa(item),
            "etymology": head.get("etymology", ""),
            "morphology": morphology,
            "morphology_note": self.structure["notes"].get(item, []),
            "synonyms": unique(s for s in synonyms if s.casefold() != item)[:8],
            "antonyms": unique(s for s in antonyms if s.casefold() != item)[:8],
            "compounds": unique(s for s in compounds if s.casefold() != item)[:8],
            "examples": unique(examples),
            "verse": self.structure["verse"].get(item, {}),
            "sources": sources,
        }
