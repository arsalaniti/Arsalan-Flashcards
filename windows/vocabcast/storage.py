from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fsrs import Card, Rating, Scheduler

from .config import FSRS_VERSION
from .domain import Candidate, CardContent, Segment, UserError, utcnow

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS decks(
 id TEXT PRIMARY KEY, job_id TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
 category_id INTEGER REFERENCES categories(id), created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vocabulary(
 id TEXT PRIMARY KEY, item TEXT NOT NULL, sense_id TEXT NOT NULL, known INTEGER NOT NULL DEFAULT 0,
 fsrs TEXT NOT NULL, due TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS deck_cards(
 deck_id TEXT REFERENCES decks(id) ON DELETE CASCADE,
 vocab_id TEXT REFERENCES vocabulary(id), content TEXT NOT NULL,
 PRIMARY KEY(deck_id,vocab_id));
CREATE TABLE IF NOT EXISTS occurrences(
 deck_id TEXT REFERENCES decks(id) ON DELETE CASCADE, vocab_id TEXT REFERENCES vocabulary(id),
 frequency INTEGER NOT NULL, timestamps TEXT NOT NULL, forms TEXT NOT NULL,
 PRIMARY KEY(deck_id,vocab_id));
CREATE TABLE IF NOT EXISTS reviews(
 id TEXT PRIMARY KEY, vocab_id TEXT REFERENCES vocabulary(id), rating INTEGER NOT NULL,
 at TEXT NOT NULL, previous TEXT NOT NULL, result TEXT NOT NULL,
 log TEXT NOT NULL, scheduler TEXT NOT NULL, fsrs_version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY, title TEXT NOT NULL, spec TEXT NOT NULL,
 state TEXT NOT NULL, stage TEXT NOT NULL, checkpoint INTEGER NOT NULL DEFAULT 0,
 minimum TEXT NOT NULL, include_unknown INTEGER NOT NULL, error TEXT,
 confirmed TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS segments(
 job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE, sequence INTEGER NOT NULL,
 chunk INTEGER NOT NULL, content TEXT NOT NULL, PRIMARY KEY(job_id,sequence));
CREATE TABLE IF NOT EXISTS candidates(
 job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE, key TEXT NOT NULL,
 content TEXT NOT NULL, PRIMARY KEY(job_id,key));
CREATE TABLE IF NOT EXISTS drafts(
 job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE, key TEXT NOT NULL,
 content TEXT NOT NULL, PRIMARY KEY(job_id,key));
CREATE TABLE IF NOT EXISTS candidate_edits(
 job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE, origin_key TEXT NOT NULL,
 content TEXT NOT NULL, PRIMARY KEY(job_id,origin_key));
CREATE INDEX IF NOT EXISTS vocab_due ON vocabulary(known,due);
CREATE INDEX IF NOT EXISTS review_at ON reviews(at);
CREATE INDEX IF NOT EXISTS segment_job ON segments(job_id,chunk);
"""


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Store:
    """Short-lived connections; GUI and workers never share SQLite connections."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise UserError("این پایگاه‌داده با نسخهٔ جدیدتری ساخته شده؛ برنامه را به‌روز کن.")
            db.executescript(SCHEMA)
            if version < 2:
                db.execute("INSERT OR IGNORE INTO candidate_edits SELECT job_id,key,content FROM candidates")
            db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        stored = self.get_setting("fsrs_version", FSRS_VERSION)
        if stored != FSRS_VERSION:
            raise UserError("نسخهٔ زمان‌بندی با داده‌ها هماهنگ نیست؛ بازیابی یا مهاجرت نسخه لازم است.")
        self.set_setting("fsrs_version", FSRS_VERSION)
        self.set_setting("scheduler", self.get_setting("scheduler", Scheduler().to_json()))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=30000")
        try:
            with db:
                yield db
        finally:
            db.close()

    def get_setting(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, dumps(value)))

    def new_job(self, title, spec, minimum="B1", include_unknown=True) -> str:
        jid = str(uuid.uuid4())
        with self.connect() as db:
            db.execute(
                "INSERT INTO jobs(id,title,spec,state,stage,minimum,include_unknown,created) "
                "VALUES (?,?,?,'pending','import',?,?,?)",
                (jid, title, dumps(spec), minimum, int(include_unknown), utcnow().isoformat()),
            )
        return jid

    def job(self, jid):
        with self.connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if row is None:
            raise UserError("این پردازش پیدا نشد.")
        result = dict(row)
        result["spec"] = json.loads(result["spec"])
        return result

    def update_job(self, jid, **values):
        allowed = {
            "title",
            "state",
            "stage",
            "checkpoint",
            "minimum",
            "include_unknown",
            "error",
            "confirmed",
        }
        if not values or not values.keys() <= allowed:
            raise ValueError("Invalid job update")
        with self.connect() as db:
            db.execute(
                "UPDATE jobs SET " + ",".join(f"{k}=?" for k in values) + " WHERE id=?",
                (*values.values(), jid),
            )

    def pending_jobs(self):
        with self.connect() as db:
            return [
                dict(r)
                for r in db.execute("SELECT * FROM jobs WHERE state!='completed' ORDER BY created DESC")
            ]

    def update_spec(self, jid, spec):
        with self.connect() as db:
            db.execute("UPDATE jobs SET spec=? WHERE id=?", (dumps(spec), jid))

    def discard_job(self, jid):
        with self.connect() as db:
            db.execute("DELETE FROM jobs WHERE id=? AND state!='completed'", (jid,))

    def recover_jobs(self):
        with self.connect() as db:
            db.execute(
                "UPDATE jobs SET state='interrupted', error=? WHERE state='running'",
                ("برنامه بسته شد؛ می‌توانی پردازش را ادامه بدهی.",),
            )

    def save_chunk(self, jid: str, chunk: int, segments: list[Segment]):
        with self.connect() as db:
            sequence = db.execute(
                "SELECT COALESCE(MAX(sequence),-1)+1 FROM segments WHERE job_id=?", (jid,)
            ).fetchone()[0]
            for seg in segments:
                db.execute(
                    "INSERT INTO segments VALUES (?,?,?,?)", (jid, sequence, chunk, dumps(seg.__dict__))
                )
                sequence += 1
            db.execute("UPDATE jobs SET checkpoint=? WHERE id=?", (chunk + 1, jid))

    def segments(self, jid):
        with self.connect() as db:
            rows = db.execute(
                "SELECT content FROM segments WHERE job_id=? ORDER BY sequence", (jid,)
            ).fetchall()
        return [Segment(**json.loads(r[0])) for r in rows]

    def save_candidates(self, jid, candidates, *, preview=None):
        with self.connect() as db:
            db.execute("DELETE FROM candidates WHERE job_id=?", (jid,))
            db.executemany(
                "INSERT INTO candidates VALUES (?,?,?)",
                ((jid, c.key, dumps(c.to_dict())) for c in candidates),
            )
            for c in candidates:
                for origin in c.extra.get("origin_keys", [c.key]):
                    db.execute(
                        "INSERT OR REPLACE INTO candidate_edits VALUES (?,?,?)",
                        (jid, origin, dumps(c.to_dict())),
                    )
            if preview is not None:
                db.execute(
                    "UPDATE jobs SET minimum=?,include_unknown=?,stage='preview',"
                    "state='awaiting_confirmation',confirmed=NULL,error=NULL WHERE id=?",
                    (preview[0], int(preview[1]), jid),
                )

    def candidate_edits(self, jid):
        with self.connect() as db:
            return {
                r[0]: Candidate(**json.loads(r[1]))
                for r in db.execute("SELECT origin_key,content FROM candidate_edits WHERE job_id=?", (jid,))
            }

    def candidates(self, jid) -> list[Candidate]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT content FROM candidates WHERE job_id=? ORDER BY rowid", (jid,)
            ).fetchall()
        return [Candidate(**json.loads(r[0])) for r in rows]

    def save_draft(self, jid, key, content):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO drafts VALUES (?,?,?)", (jid, key, dumps(content.to_dict())))

    def drafts(self, jid):
        with self.connect() as db:
            return {
                r[0]: CardContent(**json.loads(r[1]))
                for r in db.execute("SELECT key,content FROM drafts WHERE job_id=?", (jid,))
            }

    def save_reviewed_draft(self, jid, old_key, candidate, card):
        with self.connect() as db:
            if (
                candidate.key != old_key
                and db.execute(
                    "SELECT 1 FROM candidates WHERE job_id=? AND key=?", (jid, candidate.key)
                ).fetchone()
            ):
                raise UserError("این معنی با نامزد دیگری یکسان شده؛ آن‌ها را در پیش‌نمایش واژه‌ها ادغام کن.")
            changed = db.execute(
                "UPDATE candidates SET key=?,content=? WHERE job_id=? AND key=?",
                (candidate.key, dumps(candidate.to_dict()), jid, old_key),
            )
            if changed.rowcount != 1:
                raise UserError("نامزد اصلی این کارت پیدا نشد؛ پیش‌نمایش را دوباره باز کن.")
            for origin in candidate.extra.get("origin_keys", [old_key]):
                db.execute(
                    "INSERT OR REPLACE INTO candidate_edits VALUES (?,?,?)",
                    (jid, origin, dumps(candidate.to_dict())),
                )
            if candidate.key != old_key:
                db.execute("DELETE FROM drafts WHERE job_id=? AND key=?", (jid, old_key))
            db.execute(
                "INSERT OR REPLACE INTO drafts VALUES (?,?,?)", (jid, candidate.key, dumps(card.to_dict()))
            )

    def commit_deck(self, jid: str, candidates: list[Candidate], cards: dict[str, CardContent]) -> str:
        job = self.job(jid)
        if not job["confirmed"] or job["stage"] != "generate":
            raise UserError("ابتدا پیش‌نمایش را تأیید کن.")
        selected = [c for c in candidates if c.selected]
        if not selected or any(c.key not in cards for c in selected):
            raise UserError("تولید همهٔ کارت‌های انتخابی کامل نشده است.")
        did = str(uuid.uuid4())
        with self.connect() as db:
            existing = db.execute("SELECT id FROM decks WHERE job_id=?", (jid,)).fetchone()
            if existing:
                return existing[0]
            db.execute(
                "INSERT INTO decks VALUES (?,?,?,NULL,?)", (did, jid, job["title"], utcnow().isoformat())
            )
            for c in selected:
                content = cards[c.key]
                content.validate(c)
                schedule = Card()
                db.execute(
                    "INSERT OR IGNORE INTO vocabulary(id,item,sense_id,fsrs,due) VALUES (?,?,?,?,?)",
                    (c.key, c.item, c.sense_id, schedule.to_json(), schedule.due.isoformat()),
                )
                db.execute("INSERT INTO deck_cards VALUES (?,?,?)", (did, c.key, dumps(content.to_dict())))
                db.execute(
                    "INSERT INTO occurrences VALUES (?,?,?,?,?)",
                    (did, c.key, c.frequency, dumps(c.timestamps), dumps(c.forms)),
                )
            db.execute(
                "UPDATE jobs SET state='completed',stage='completed',error=NULL,spec='{}' WHERE id=?", (jid,)
            )
            # Keep useful quotations on cards, discard full intermediate transcripts and input paths.
            for table in ("segments", "candidates", "drafts", "candidate_edits"):
                db.execute(f"DELETE FROM {table} WHERE job_id=?", (jid,))
        return did

    def decks(self):
        with self.connect() as db:
            return [
                dict(r)
                for r in db.execute("""SELECT d.*, c.name category, COUNT(dc.vocab_id) count,
              COALESCE(SUM(json_extract(dc.content, '$.answer_status')='pending'),0) pending
              FROM decks d LEFT JOIN categories c ON d.category_id=c.id
              LEFT JOIN deck_cards dc ON d.id=dc.deck_id GROUP BY d.id ORDER BY d.created DESC""")
            ]

    def categories(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM categories ORDER BY name")]

    def add_category(self, name):
        name = name.strip()
        if not name:
            raise UserError("نام دسته را وارد کن.")
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO categories(name) VALUES (?)", (name,))
            return db.execute("SELECT id FROM categories WHERE name=?", (name,)).fetchone()[0]

    def edit_deck(self, did, title, category_id):
        if not title.strip():
            raise UserError("نام مجموعه نمی‌تواند خالی باشد.")
        with self.connect() as db:
            db.execute("UPDATE decks SET title=?,category_id=? WHERE id=?", (title.strip(), category_id, did))
            # Source titles are display metadata, including on already-generated cards.
            for row in db.execute(
                "SELECT vocab_id,content FROM deck_cards WHERE deck_id=?", (did,)
            ).fetchall():
                content = json.loads(row[1])
                content["source_title"] = title.strip()
                db.execute(
                    "UPDATE deck_cards SET content=? WHERE deck_id=? AND vocab_id=?",
                    (dumps(content), did, row[0]),
                )

    def library(
        self, search="", deck_id=None, due_only=False, now=None, *, category_id=None, deduplicate=True
    ):
        clauses, params = [], []
        if search:
            clauses.append("(v.item LIKE ? ESCAPE '\\' OR dc.content LIKE ? ESCAPE '\\')")
            term = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            params.extend([f"%{term}%"] * 2)
        if deck_id:
            clauses.append("dc.deck_id=?")
            params.append(deck_id)
        if category_id is not None:
            clauses.append("d.category_id=?")
            params.append(category_id)
        if due_only:
            clauses.append("v.known=0 AND v.due<=?")
            clauses.append("COALESCE(json_extract(dc.content, '$.answer_status'), '') != 'pending'")
            params.append((now or utcnow()).astimezone(timezone.utc).isoformat())
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        with self.connect() as db:
            rows = db.execute(
                f"""SELECT v.*,dc.content,d.title,dc.deck_id FROM vocabulary v
              JOIN deck_cards dc ON v.id=dc.vocab_id JOIN decks d ON d.id=dc.deck_id
              {where} ORDER BY v.due,d.created,dc.rowid""",
                params,
            ).fetchall()
        result, seen = [], set()
        for row in rows:
            if deduplicate and row["id"] in seen:
                continue
            seen.add(row["id"])
            item = dict(row)
            item["content"] = json.loads(item["content"])
            result.append(item)
        return result

    def set_known(self, vid, known=True):
        with self.connect() as db:
            db.execute("UPDATE vocabulary SET known=?,version=version+1 WHERE id=?", (int(known), vid))

    def sources(self, vid):
        with self.connect() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT d.id,d.title,o.frequency FROM decks d "
                    "JOIN occurrences o ON o.deck_id=d.id WHERE o.vocab_id=? ORDER BY d.created",
                    (vid,),
                )
            ]

    def edit_card(self, deck_id, vid, content):
        from .domain import ANSWER_PENDING, ANSWER_SUGGESTED, SOURCE_TRANSLATION_PENDING, CardContent

        content = dict(content)
        with self.connect() as db:
            old = db.execute(
                "SELECT content FROM deck_cards WHERE deck_id=? AND vocab_id=?", (deck_id, vid)
            ).fetchone()
            if not old:
                raise UserError("کارت پیدا نشد.")
            original = json.loads(old[0])
            warnings = list(content.get("warnings", ()))
            provenance = list(content.get("provenance", ()))
            if not content.get("answer_status"):
                content["answer_status"] = "suggested" if content["persian"].strip() else "pending"
            if content["persian"] != original["persian"]:
                content["answer_status"] = "manual" if content["persian"].strip() else "pending"
                if original["contextual_meaning"] == original["persian"] == content["contextual_meaning"]:
                    content["contextual_meaning"] = content["persian"]
                warnings = [message for message in warnings if message not in (ANSWER_PENDING, ANSWER_SUGGESTED)]
                if content["answer_status"] == "pending":
                    warnings.append(ANSWER_PENDING)
                provenance = [entry for entry in provenance if not entry.startswith("Persian answer:")]
                if content["persian"]:
                    provenance.append("Persian answer: edited by user")
            if content["source_translation"] != original["source_translation"]:
                content["sentence_translation_status"] = "manual" if content["source_translation"] else "pending"
                warnings = [message for message in warnings if message != SOURCE_TRANSLATION_PENDING]
                if not content["source_translation"]:
                    warnings.append(SOURCE_TRANSLATION_PENDING)
                provenance = [entry for entry in provenance if not entry.startswith("Source sentence:")]
                if content["source_translation"]:
                    provenance.append("Source sentence: translation edited by user")
            if content["simple_example"] != original["simple_example"]:
                example = content["simple_example"]
                content["examples"] = list(dict.fromkeys(x for x in (
                    example, *[s for s in content.get("examples", ()) if s != original["simple_example"]]
                ) if x))
                translations = dict(content.get("example_translations", {}))
                if content["example_translation"] == original["example_translation"]:
                    content["example_translation"] = ""
                status = "manual" if content["example_translation"] else ""
                if not content["example_translation"] and example in translations:
                    content["example_translation"] = translations[example]
                    status = "reference"
                content["example_translations"] = {s: t for s, t in translations.items()
                                                   if s in content["examples"] and s != example}
                content["example_translation_status"] = status
            elif content["example_translation"] != original["example_translation"]:
                content["example_translation_status"] = "manual" if content["example_translation"] else ""
            if any(content[key] != original[key] for key in ("simple_example", "example_translation")):
                provenance = [entry for entry in provenance if not entry.startswith("Additional example:")]
            content["warnings"] = warnings
            content["provenance"] = provenance
            card = CardContent(**content)

            for field in ("item", "source_title", "source_sentence", "start", "passage"):
                if original[field] != content[field]:
                    raise ValueError("Cannot change source provenance")
            candidate = Candidate(
                original["item"],
                "stored",
                original["pos"],
                original["level"],
                original["definition"],
                original["source_sentence"],
                original["start"],
                original["passage"],
            )
            card.validate(candidate)
            db.execute(
                "UPDATE deck_cards SET content=? WHERE deck_id=? AND vocab_id=?",
                (dumps(content), deck_id, vid),
            )

    def rate(self, vid, rating, expected_version, request_id=None, at=None):
        if rating not in (1, 2, 3, 4):
            raise UserError("یکی از چهار امتیاز مرور را انتخاب کن.")
        if at is not None and (at.tzinfo is None or at.utcoffset() is None):
            raise UserError("زمان مرور باید منطقهٔ زمانی داشته باشد.")
        at = (at or utcnow()).astimezone(timezone.utc)
        rid = request_id or str(uuid.uuid4())
        scheduler_json = self.get_setting("scheduler")
        scheduler = Scheduler.from_json(scheduler_json)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous_result = db.execute(
                "SELECT result,vocab_id,rating FROM reviews WHERE id=?", (rid,)
            ).fetchone()
            if previous_result:
                if previous_result[1] != vid or previous_result[2] != rating:
                    raise UserError("شناسهٔ این مرور قبلاً برای کارت یا امتیاز دیگری استفاده شده است.")
                return Card.from_json(previous_result[0])
            row = db.execute("SELECT * FROM vocabulary WHERE id=?", (vid,)).fetchone()
            reviewable = db.execute(
                "SELECT 1 FROM deck_cards WHERE vocab_id=? "
                "AND COALESCE(json_extract(content,'$.answer_status'),'')!='pending' LIMIT 1", (vid,)
            ).fetchone()
            if not row or row["known"] or not reviewable:
                raise UserError("این کارت در صف مرور نیست.")
            if row["version"] != expected_version:
                raise UserError("این کارت قبلاً تغییر کرده؛ صف مرور را تازه کن.")
            card = Card.from_json(row["fsrs"])
            if card.last_review and at < card.last_review:
                raise UserError("ساعت دستگاه از زمان مرور قبلی عقب‌تر است؛ ساعت را اصلاح کن.")
            updated, log = scheduler.review_card(card, Rating(rating), review_datetime=at)
            db.execute(
                "UPDATE vocabulary SET fsrs=?,due=?,version=version+1 WHERE id=?",
                (updated.to_json(), updated.due.isoformat(), vid),
            )
            db.execute(
                "INSERT INTO reviews VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    rid,
                    vid,
                    int(rating),
                    at.isoformat(),
                    row["fsrs"],
                    updated.to_json(),
                    log.to_json(),
                    scheduler_json,
                    FSRS_VERSION,
                ),
            )
        return updated

    def stats(self):
        with self.connect() as db:
            return dict(
                db.execute(
                    """SELECT COUNT(*) total,COALESCE(SUM(known),0) known,
              COALESCE(SUM(known=0 AND due<=? AND EXISTS (
                SELECT 1 FROM deck_cards dc WHERE dc.vocab_id=vocabulary.id
                AND COALESCE(json_extract(dc.content, '$.answer_status'),'')!='pending')),0) due
                FROM vocabulary""",
                    (utcnow().isoformat(),),
                ).fetchone()
            )

    def review_dashboard(self, now=None):
        local = now or datetime.now().astimezone()
        if local.tzinfo is None or local.utcoffset() is None:
            raise ValueError("Dashboard time must be timezone-aware")
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
        start = midnight.astimezone(timezone.utc).isoformat()
        end = (midnight + timedelta(days=1)).astimezone(timezone.utc).isoformat()
        with self.connect() as db:
            row = db.execute(
                "SELECT COUNT(*) reviews, COUNT(DISTINCT vocab_id) words FROM reviews WHERE at>=? AND at<?",
                (start, end),
            ).fetchone()
            new = db.execute(
                "SELECT COUNT(*) FROM vocabulary v WHERE known=0 AND NOT EXISTS "
                "(SELECT 1 FROM reviews r WHERE r.vocab_id=v.id) AND EXISTS "
                "(SELECT 1 FROM deck_cards dc WHERE dc.vocab_id=v.id AND "
                "COALESCE(json_extract(dc.content,'$.answer_status'),'')!='pending')"
            ).fetchone()[0]
        return {"reviews_today": row[0], "words_today": row[1], "new": new}

    def backup(self, target: Path):
        target = Path(target)
        if target.resolve() == self.path.resolve():
            raise UserError("مسیر پشتیبان باید با پایگاه‌دادهٔ اصلی متفاوت باشد.")
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".partial")
        try:
            with self.connect() as source:
                destination = sqlite3.connect(temp)
                try:
                    source.backup(destination)
                finally:
                    destination.close()
            temp.replace(target)
        except (sqlite3.Error, OSError) as exc:
            raise UserError("پشتیبان ذخیره نشد؛ فضای دیسک و دسترسی پوشه را بررسی کن.") from exc
        finally:
            temp.unlink(missing_ok=True)

    def restore(self, source: Path):
        source = Path(source)
        if source.resolve() == self.path.resolve():
            raise UserError("فایل پشتیبان متفاوتی را انتخاب کن.")
        staging = self.path.with_name(self.path.name + ".restore")
        try:
            db = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("Integrity")
                if db.execute("PRAGMA user_version").fetchone()[0] not in (1, SCHEMA_VERSION):
                    raise ValueError("Schema")
                version = json.loads(
                    db.execute("SELECT value FROM settings WHERE key='fsrs_version'").fetchone()[0]
                )
                if version != FSRS_VERSION:
                    raise ValueError("Scheduler")
                columns = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if (
                    not {
                        "settings",
                        "categories",
                        "decks",
                        "vocabulary",
                        "reviews",
                        "jobs",
                        "deck_cards",
                        "occurrences",
                        "segments",
                        "candidates",
                        "drafts",
                    }
                    <= columns
                ):
                    raise ValueError("Tables")
                for (value,) in db.execute("SELECT fsrs FROM vocabulary"):
                    Card.from_json(value)
                Scheduler.from_json(
                    json.loads(db.execute("SELECT value FROM settings WHERE key='scheduler'").fetchone()[0])
                )
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Relationships")
                destination = sqlite3.connect(staging)
                try:
                    db.backup(destination)
                    destination.executescript(SCHEMA)
                    destination.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                    destination.commit()
                finally:
                    destination.close()
            finally:
                db.close()
            staging.replace(self.path)
        except (sqlite3.Error, ValueError, TypeError, KeyError, OSError) as exc:
            raise UserError("این فایل پشتیبان معتبر یا سازگار نیست.") from exc
        finally:
            staging.unlink(missing_ok=True)
