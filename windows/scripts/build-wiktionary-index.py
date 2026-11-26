"""Compile the English Wiktextract gzip dump to the distributable CEFR index."""
import argparse
import csv
import gzip
import json
import re
from collections import defaultdict
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "vocabcast" / "assets"
OLD = {"archaic", "obsolete", "dated", "misspelling", "nonstandard", "eye-dialect", "form-of"}
PERSIAN = re.compile(r"[\u0621-\u063a\u0641-\u064a\u067e\u0686\u0698\u06a9\u06af\u06cc]")
ENTRY = re.compile(r'"word":\s*"([^"\\]+)"\s*,\s*"lang(?:_code)?":')
SIMPLE = re.compile(r"^[a-z][a-z' -]{0,75}[a-z]$")


def read_words():
    words = set()
    for name in ("cefrj.csv", "octanove.csv"):
        with (ASSETS / name).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                words.update(w.strip().casefold() for w in row["headword"].split("/"))
    words.update(json.loads((ASSETS / "bilingual.json").read_text(encoding="utf-8")))
    entries = json.loads((ASSETS / "bilingual_senses.json").read_text(encoding="utf-8"))["entries"]
    words.update(entry["item"] for entry in entries.values())
    words.update(("take over", "wear off", "break even", "accrual", "neuroplasticity", "unhelpful",
                  "misinterpret", "overestimate", "counterproductive", "wavelength", "photosynthesis"))
    return words


def unique(values, maximum):
    return list(dict.fromkeys(v for v in values if v))[:maximum]


def relations(record, field):
    return unique(
        (r["word"].strip() for r in record.get(field, []) if SIMPLE.fullmatch(r.get("word", ""))), 10
    )


def translations(rows):
    return unique(
        (r["word"] for r in rows
         if r.get("lang_code", r.get("code")) == "fa" and PERSIAN.search(r.get("word", ""))
         and len(r["word"]) < 70 and not (set(r.get("tags", ())) & OLD)), 5
    )


def composition(row):
    for template in row.get("etymology_templates", []):
        args = template.get("args", {})
        name = template.get("name")
        if args.get("1") != "en":
            continue
        start = 2
        if name == "ety" and args.get("2") in (":af", ":compound"):
            start = 3
        elif name not in ("affix", "af", "prefix", "suffix", "compound", "com"):
            continue
        parts = [
            re.sub(r"<[^>]+>", "", args[str(i)]).strip() for i in range(start, start + 6)
            if args.get(str(i), "").strip()
        ]
        if name == "prefix" and parts and not parts[0].endswith("-"):
            parts[0] += "-"
        if name == "suffix" and parts and not parts[-1].startswith("-"):
            parts[-1] = "-" + parts[-1]
        if len(parts) >= 2 and all(re.fullmatch(r"-?[a-z]{1,30}-?", p) for p in parts):
            word = row["word"].casefold()
            if word.replace("-", "").replace(" ", "") == "".join(p.strip("-") for p in parts):
                return parts
    return []


def etymology(row):
    value = " ".join(row.get("etymology_text", "").split())
    if value.startswith("Etymology tree"):
        match = re.search(r"\b(?:Inherited from|From|Borrowed from|Derived from)\b", value)
        value = value[match.start():] if match else ""
    if len(value) > 500:
        match = re.search(r"(?<=[.!?])\s", value[70:500])
        value = value[:70 + match.start()] if match else ""
    return value


def entry(row):
    senses = []
    unaligned = row.get("translations", [])
    for sense in row.get("senses", ()):
        gloss = " ".join(sense.get("glosses", ()))
        if not gloss or len(gloss) > 500 or set(sense.get("tags", ())) & OLD:
            continue
        examples = unique((e["text"] for e in sense.get("examples", [])
                           if e.get("type") == "example" and not e.get("ref")
                           and 4 <= len(e.get("text", "").split()) <= 35), 4)
        data = {"gloss": gloss}
        for key, items in (
            ("fa", translations(sense.get("translations", []))),
            ("examples", examples),
            ("synonyms", relations(sense, "synonyms")),
            ("antonyms", relations(sense, "antonyms")),
            ("compounds", [word for word in relations(sense, "derived") if " " in word or "-" in word]),
        ):
            if items:
                data[key] = items
        senses.append(data)
    if not senses:
        return None
    if len(senses) == 1 and not senses[0].get("fa"):
        terms = translations(t for t in unaligned if t.get("sense", "").casefold().strip(".") ==
                             senses[0]["gloss"].casefold().strip("."))
        if terms:
            senses[0]["fa"] = terms
    out = {"pos": row["pos"], "senses": senses}
    sounds = [s for s in row.get("sounds", ()) if s.get("ipa", "").startswith("/")]
    us = next((s["ipa"] for s in sounds if "General-American" in s.get("tags", ())), "")
    ipa = us or next((s["ipa"] for s in sounds if not s.get("tags")), "")
    for key, value in (
        ("ipa", ipa), ("etymology", etymology(row)), ("components", composition(row)),
        ("compounds", [word for word in relations(row, "derived") if " " in word or "-" in word]),
    ):
        if value:
            out[key] = value
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dump", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    targets = read_words()
    index = defaultdict(list)
    with gzip.open(args.dump, "rt", encoding="utf-8") as stream:
        for line in stream:
            # Only decode JSON for candidate words. The dump is larger than available RAM.
            words = ENTRY.findall(line)
            if not any(w.casefold() in targets for w in words):
                continue
            row = json.loads(line)
            item = row.get("word", "").casefold()
            if row.get("lang_code") == "en" and item in targets and row["word"] == item:
                value = entry(row)
                if value:
                    index[item].append(value)
    data = json.dumps(index, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    args.output.write_bytes(gzip.compress(data, mtime=0))
    bilingual = sum(any(s.get("fa") for r in rs for s in r["senses"]) for rs in index.values())
    print(f"{len(index)} headwords; {bilingual} with sense-linked Persian translations")


if __name__ == "__main__":
    main()
