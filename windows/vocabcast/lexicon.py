from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import defaultdict
from functools import lru_cache

import nltk
from nltk.corpus import cmudict, wordnet as wn

from .config import ASSETS
from .domain import Candidate, LEVELS, Segment, UserError, qualifies
from .models import check_cancel

LATIN = r"A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f"
TOKENS = re.compile(rf"[{LATIN}]+(?:['’\-][{LATIN}]+)*")
STOP = set(
    "a an the of to in for on at and or is are was were be been it this that with from as by we you they i he she its their our your not".split()
)
POS_NAMES = {"n": "noun", "v": "verb", "a": "adjective", "s": "adjective", "r": "adverb"}
POS_CODES = {"noun": "n", "verb": "v", "adjective": "a", "adverb": "r"}
GRAMMAR_NAMES = {
    "IN": "preposition / conjunction",
    "CC": "conjunction",
    "DT": "determiner",
    "PDT": "determiner",
    "WDT": "determiner",
    "PRP": "pronoun",
    "PRP$": "pronoun",
    "WP": "pronoun",
    "WP$": "pronoun",
    "TO": "preposition",
    "MD": "modal verb",
    "RP": "particle",
    "EX": "existential",
    "UH": "interjection",
    "CD": "number",
}


def tokens(text):
    return [m.group().lower().replace("’", "'") for m in TOKENS.finditer(text)]


def pos_code(tag):
    return {"N": "n", "V": "v", "J": "a", "R": "r"}.get(tag[:1])


class Lexicon:
    def __init__(self):
        resource = str(ASSETS / "nltk_data")
        if resource not in nltk.data.path:
            nltk.data.path.insert(0, resource)
        self.levels = defaultdict(list)
        self.word_levels = defaultdict(list)
        for filename, source in (("cefrj.csv", "CEFR-J 1.5"), ("octanove.csv", "Octanove 1.0")):
            with (ASSETS / filename).open(encoding="utf-8-sig", newline="") as file:
                for row in csv.DictReader(file):
                    for variant in row["headword"].lower().split("/"):
                        if row["CEFR"] in LEVELS:
                            self.levels[variant, row["pos"]].append((row["CEFR"], source))
                            self.word_levels[variant].append((row["CEFR"], source))
        self.curated = json.loads((ASSETS / "bilingual.json").read_text(encoding="utf8"))
        editorial = json.loads((ASSETS / "bilingual_senses.json").read_text(encoding="utf8"))
        self.editorial_entries = editorial["entries"]
        self.editorial_by_item = defaultdict(list)
        for key, entry in self.editorial_entries.items():
            self.editorial_by_item[entry["item"]].append((key, entry))
        self.context_glossary = json.loads((ASSETS / "context-translation.json").read_text(encoding="utf8"))
        self.pronunciations = cmudict.dict()
        self.phrases = {name.replace("_", " ") for name in wn.all_lemma_names() if "_" in name}
        self.phrases.update(k for k, p in self.levels if " " in k)
        self.phrases.update(k for k in self.curated if " " in k)
        self.phrases.update(k for k in self.editorial_by_item if " " in k)
        self.phrases.update(k for k in self.context_glossary if " " in k)
        self.context_verb_phrases = {
            phrase for phrase in self.context_glossary if " " in phrase and self.senses(phrase, "v")
        }
        self.context_verb_starts = defaultdict(set)
        for phrase in self.context_verb_phrases:
            parts = phrase.split()
            self.context_verb_starts[parts[0]].add(len(parts))
        self.phrase_starts = defaultdict(set)
        for phrase in self.phrases:
            parts = phrase.split()
            self.phrase_starts[parts[0]].add(len(parts))

    @lru_cache(maxsize=50000)
    def lemma(self, word, code):
        if code:
            return wn.morphy(word, code) or word
        return word

    @lru_cache(maxsize=50000)
    def senses(self, item, code=None):
        return wn.synsets(item.replace(" ", "_"), pos=code)

    def classify(self, item, pos):
        entries = self.levels.get((item, pos), [])
        if not entries:
            entries = self.word_levels.get(item, [])
        if not entries:
            return None, "Unknown — فاقد طبقه‌بندی قابل اتکا"
        level = min((v[0] for v in entries), key=LEVELS.index)
        source = ", ".join(sorted({v[1] for v in entries}))
        return level, f"{source}; تقریبی در سطح واژه/نقش دستوری، نه تضمینِ معنای خاص"

    def choose_sense(self, item, sentence, code=None):
        options = self.senses(item, code) or self.senses(item)
        if not options:
            return None, True, []
        context = set(tokens(sentence)) - STOP - set(item.split())
        scored = []
        for index, sense in enumerate(options):
            description = (
                sense.definition() + " " + " ".join(sense.examples()) + " " + " ".join(sense.lemma_names())
            )
            related = set(tokens(description)) - STOP - set(item.split())
            overlap = len(context & related)
            scored.append((overlap, -index, sense))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        ambiguous = len(scored) > 1 and (scored[0][0] == 0 or scored[0][0] <= scored[1][0])
        return scored[0][2], ambiguous, [s.name() for _, _, s in scored]

    def examples_for(self, sense, item):
        if not sense:
            return []
        result = []
        target = item.split()
        for example in sense.examples():
            words = tokens(example)
            normalized = [wn.morphy(w, "v") or wn.morphy(w, "n") or w for w in words]
            if any(
                words[i : i + len(target)] == target or normalized[i : i + len(target)] == target
                for i in range(len(words) - len(target) + 1)
            ):
                result.append(example)
        return result

    def example_for(self, sense, item):
        return next(iter(self.examples_for(sense, item)), "")

    @lru_cache(maxsize=2048)
    def context_words(self, sentence):
        """Include inflectional dictionary lemmas, without stemming unrelated spellings."""
        context = set(tokens(sentence))
        for word in tuple(context):
            for code in ("n", "v", "a", "r"):
                base = wn.morphy(word, code)
                if base:
                    context.add(base)
        return frozenset(context)

    def editorial_matches(self, entry, sentence, code, context):
        if code and POS_CODES.get(entry.get("pos")) not in (None, code):
            return False
        if set(entry.get("exclude_context", [])) & context:
            return False
        if entry.get("require_context") and not (set(entry["require_context"]) & context):
            return False
        if entry.get("require_patterns") and not any(
            re.search(pattern, sentence, re.I) for pattern in entry["require_patterns"]
        ):
            return False
        return not any(re.search(pattern, sentence, re.I) for pattern in entry.get("exclude_patterns", []))

    def choose_editorial(self, item, sentence, code, sense):
        if item not in self.editorial_by_item and item not in self.curated:
            return None, "", False
        context = self.context_words(sentence)
        matches = [
            (key, entry)
            for key, entry in self.editorial_by_item.get(item, [])
            if self.editorial_matches(entry, sentence, code, context)
        ]
        if len(matches) > 1:
            # Conflicting cues must not silently select the first spelling-level meaning.
            return None, "", True
        if matches:
            key, entry = matches[0]
            return entry, key, False
        entry = self.curated.get(item)
        if entry and self.editorial_matches(entry, sentence, code, context):
            if not entry.get("sense_ids") or (sense and sense.name() in entry["sense_ids"]):
                return entry, "", False
        return None, "", False

    def editorial_for(self, candidate):
        """Recheck a stored candidate so a changed definition never inherits an old translation."""
        if not candidate.extra.get("curated"):
            return {}
        key = candidate.extra.get("editorial_id")
        entry = self.editorial_entries.get(key, {}) if key else self.curated.get(candidate.item, {})
        if entry.get("definition") != candidate.definition or entry.get("pos") != candidate.pos:
            return {}
        return entry

    def candidate(self, item, surface, code, sentence, seg, grammatical_pos=None):
        original_code = code
        if not grammatical_pos and item in self.editorial_by_item:
            context = self.context_words(sentence)
            supported = {
                POS_CODES.get(entry["pos"])
                for _, entry in self.editorial_by_item.get(item, [])
                if self.editorial_matches(entry, sentence, None, context)
            }
            if len(supported) == 1 and None not in supported:
                code = next(iter(supported))
        sense, ambiguous, options = (
            (None, False, []) if grammatical_pos else self.choose_sense(item, sentence, code)
        )
        curated, editorial_id, conflicting = self.choose_editorial(item, sentence, code, sense)
        if editorial_id and curated.get("sense_ids"):
            # One editorial meaning has one stable canonical identity across paraphrases.
            canonical = curated["sense_ids"][0]
            sense = next((s for s in self.senses(item, code) if s.name() == canonical), None)
        pos = grammatical_pos or POS_NAMES.get(
            sense.pos() if sense else code, "expression" if " " in item else "unknown"
        )
        level, classification = self.classify(item, pos)
        definition = sense.definition() if sense else ""
        sense_id = sense.name() if sense else f"unclassified:{item}"
        if curated:
            # Editorial entries represent one explicit meaning. Context selection is still reviewable.
            definition = curated["definition"]
            sense_id = sense.name() if editorial_id and sense else "editorial:" + (editorial_id or item)
            pos = curated.get("pos", pos)
            level, classification = self.classify(item, pos)
            ambiguous = curated.get("ambiguous", ambiguous)
        ambiguous = ambiguous or conflicting
        if ambiguous:
            # Avoid assigning spurious distinct cards to arbitrary dictionary ties.
            context_id = hashlib.sha256(" ".join(tokens(sentence)).encode()).hexdigest()[:16]
            sense_id = "unresolved:" + item + ":" + pos + ":" + context_id
        if sense is None and curated is None and level is None and code is None and item not in self.context_glossary:
            return None
        warnings = []
        if ambiguous:
            warnings.append("معنیِ دقیق خودکار قطعی نیست؛ معنی و ترجمه را بازبینی کن.")
        if editorial_id:
            warnings.append("این معنی با نشانه‌های بافت پیشنهاد شده است؛ تطبیق آن با جمله را بررسی کن.")
        if original_code != code:
            warnings.append("نقش دستوری با نشانه‌های بافت اصلاح شده است؛ آن را بررسی کن.")
        if seg.confidence is not None and seg.confidence < 0.6:
            warnings.append("اطمینان پیاده‌سازی صوت پایین است؛ جمله را با منبع بررسی کن.")
        if seg.origin == "YouTube automatic captions":
            warnings.append(
                "زیرنویس این منبع خودکار است؛ اطمینان عددی در دسترس نیست و متن نیازمند بازبینی است."
            )
        if not definition:
            warnings.append("تعریف لغت‌نامه‌ای موجود نیست؛ پیش از ساخت، تعریف و معنی فارسی را وارد کن.")
        example = (curated or {}).get("example") or self.example_for(sense, item)
        if not example:
            warnings.append("مثال مستقل برای همین واژه موجود نیست؛ مثال را دستی اضافه کن تا قابل ساخت شود.")
        return Candidate(
            item,
            sense_id,
            pos,
            level,
            definition,
            sentence,
            seg.start,
            seg.passage,
            forms=[surface],
            timestamps=[seg.start] if seg.start is not None else [],
            ambiguous=ambiguous,
            selected=bool(definition and example and not ambiguous),
            classification=classification,
            warnings=warnings,
            extra={
                "sense_options": options,
                "confidence": seg.confidence,
                "origin": seg.origin,
                "dictionary_example": example,
                "curated": bool(curated),
                "editorial_id": editorial_id,
                "editorial_conflict": conflicting,
                "contexts": [{"sentence": sentence, "start": seg.start, "passage": seg.passage}],
            },
        )

    def extract(
        self,
        segments: list[Segment],
        minimum="B1",
        include_unknown=True,
        progress=lambda message, fraction: None,
        cancel=None,
    ):
        if not segments:
            raise UserError("متنی برای تحلیل پیدا نشد.")
        candidates = {}
        english_characters = sum(len("".join(TOKENS.findall(s.text))) for s in segments)
        if english_characters < 2:
            raise UserError("واژهٔ انگلیسی پیدا نشد؛ زبان و متن منبع را بررسی کن.")
        for si, seg in enumerate(segments):
            check_cancel(cancel)
            # Text only; hour-long waveforms are never loaded by this component.
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", seg.text):
                matches = list(TOKENS.finditer(sentence))
                words = [m.group().replace("’", "'") for m in matches]
                if not words:
                    continue
                # Preserve punctuation for the tagger, then map tags back to the original lexical spans.
                # Removing question marks/commas caused ordinary verbs to be tagged as nouns.
                tag_matches = list(re.finditer(TOKENS.pattern + r"|[^\w\s]", sentence))
                tagged_context = nltk.pos_tag([m.group().replace("’", "'") for m in tag_matches])
                tags_by_start = {m.start(): tag for m, (_, tag) in zip(tag_matches, tagged_context)}
                tagged = [(word, tags_by_start[m.start()]) for word, m in zip(words, matches)]
                written = [word.lower() for word, _ in tagged]
                base = [self.lemma(w, pos_code(tag)) for w, (_, tag) in zip(written, tagged)]
                found = []
                for i, (word, tag) in enumerate(tagged):
                    code = pos_code(tag)
                    item = base[i]
                    if len(item) < 2 or (
                        tag in ("NNP", "NNPS") and not self.senses(item) and not self.curated.get(item)
                    ):
                        continue
                    found.append(
                        (item, word, code, None if code else GRAMMAR_NAMES.get(tag, "function word"))
                    )
                    verb = self.lemma(written[i], "v")
                    sizes = self.phrase_starts.get(item, set()) | self.phrase_starts.get(written[i], set())
                    sizes |= self.context_verb_starts.get(verb, set())
                    for size in sorted(sizes):
                        if i + size > len(base):
                            continue
                        original_phrase = " ".join(written[i : i + size])
                        phrase = original_phrase if original_phrase in self.phrases else " ".join(base[i : i + size])
                        surface = sentence[matches[i].start() : matches[i + size - 1].end()]
                        # Do not match across arbitrary punctuation.
                        if re.search(r"[,.!?;:]", surface):
                            continue
                        if phrase in self.phrases:
                            found.append((phrase, surface, None, None))
                        else:
                            # A tagger can call an inflected verb an adverb in a fixed expression.
                            verb_phrase = " ".join((verb, *written[i + 1 : i + size]))
                            if verb_phrase in self.context_verb_phrases:
                                found.append((verb_phrase, surface, "v", None))
                    # Separable phrasal verbs: "give it up", "turn the lights off".
                    if code == "v":
                        for j in range(i + 2, min(len(base), i + 6)):
                            if tagged[j][1] not in ("RP", "IN", "RB") or any(
                                pos_code(tagged[k][1]) == "v" for k in range(i + 1, j)
                            ):
                                continue
                            phrase = item + " " + base[j]
                            if phrase in self.phrases and not re.search(
                                r"[,.!?;:]", sentence[matches[i].start() : matches[j].end()]
                            ):
                                found.append(
                                    (phrase, sentence[matches[i].start() : matches[j].end()], "v", None)
                                )
                    # Productive collocations are suggestions, never invented dictionary senses.
                    if (
                        i + 1 < len(base)
                        and tag in ("JJ", "JJR", "JJS", "NN", "NNS")
                        and tagged[i + 1][1] in ("NN", "NNS")
                    ):
                        phrase = " ".join(base[i : i + 2])
                        surface = sentence[matches[i].start() : matches[i + 1].end()]
                        if phrase not in self.phrases and not re.search(r"[,.!?;:]", surface):
                            found.append((phrase, surface, "collocation", None))
                for item, surface, code, grammatical_pos in found:
                    if code == "collocation":
                        candidate = Candidate(
                            item,
                            "collocation:" + item,
                            "collocation",
                            None,
                            "",
                            sentence.strip(),
                            seg.start,
                            seg.passage,
                            forms=[surface],
                            timestamps=[seg.start] if seg.start is not None else [],
                            ambiguous=True,
                            selected=False,
                            classification="Unknown — هم‌آیند پیشنهادی بر پایهٔ نقش دستوری",
                            warnings=["این ترکیب فقط هم‌آیند پیشنهادی است؛ معنی و مثال را دستی بررسی کن."],
                            extra={
                                "dictionary_example": "",
                                "contexts": [
                                    {"sentence": sentence.strip(), "start": seg.start, "passage": seg.passage}
                                ],
                            },
                        )
                    else:
                        candidate = self.candidate(
                            item, surface, code, sentence.strip(), seg, grammatical_pos=grammatical_pos
                        )
                    if candidate is None or not qualifies(candidate.level, minimum, include_unknown):
                        continue
                    # Each token occurrence counts; different expressions retain different identities.
                    if candidate.key in candidates:
                        old = candidates[candidate.key]
                        old.frequency += 1
                        if surface not in old.forms:
                            old.forms.append(surface)
                        if seg.start is not None:
                            old.timestamps.append(seg.start)
                        for context in candidate.extra.get("contexts", []):
                            if context not in old.extra.setdefault("contexts", []):
                                old.extra["contexts"].append(context)
                    else:
                        candidates[candidate.key] = candidate
            progress(f"تحلیل واژه‌ها — بخش {si + 1} از {len(segments)}", (si + 1) / len(segments))
        return sorted(candidates.values(), key=lambda c: (-c.frequency, c.item))

    @lru_cache(maxsize=20000)
    def ipa(self, item):
        """Broad US transcription from CMU ARPABET; not a recorded human voice."""
        phones = self.pronunciations.get(item.lower())
        if not phones:
            return ""
        mapping = {
            "AA": "ɑ",
            "AE": "æ",
            "AH": "ʌ",
            "AO": "ɔ",
            "AW": "aʊ",
            "AY": "aɪ",
            "B": "b",
            "CH": "tʃ",
            "D": "d",
            "DH": "ð",
            "EH": "ɛ",
            "ER": "ɝ",
            "EY": "eɪ",
            "F": "f",
            "G": "ɡ",
            "HH": "h",
            "IH": "ɪ",
            "IY": "i",
            "JH": "dʒ",
            "K": "k",
            "L": "l",
            "M": "m",
            "N": "n",
            "NG": "ŋ",
            "OW": "oʊ",
            "OY": "ɔɪ",
            "P": "p",
            "R": "ɹ",
            "S": "s",
            "SH": "ʃ",
            "T": "t",
            "TH": "θ",
            "UH": "ʊ",
            "UW": "u",
            "V": "v",
            "W": "w",
            "Y": "j",
            "Z": "z",
            "ZH": "ʒ",
        }
        result = ""
        for phone in phones[0]:
            base = phone.rstrip("012")
            value = mapping.get(base)
            if value is None:
                return ""
            if phone == "AH0":
                value = "ə"
            if phone == "ER0":
                value = "ɚ"
            # Omit stress: placing it before a vowel without syllabification gives misleading IPA.
            result += value
        return "/" + result + "/"
