from __future__ import annotations

import shutil
from pathlib import Path

from .acquisition import Resolver
from .config import Paths
from .domain import Cancelled, UserError, generation_signature, merge_candidates, qualifies, utcnow
from .enrichment import Enricher, LocalTranslator
from .translation import ContextTranslation
from .lexicon import Lexicon
from .media import Transcriber, iter_audio, probe
from .models import ModelManager, check_cancel, hardware, sha256
from .storage import Store
from .transcripts import read_transcript


class Pipeline:
    def __init__(self, paths: Paths):
        self.paths = paths
        self.paths.ensure()
        self.store = Store(paths.db)
        self.models = ModelManager(paths.models)
        self._lexicon = None

    @property
    def lexicon(self):
        if self._lexicon is None:
            self._lexicon = Lexicon()
        return self._lexicon

    def cleanup_temporary(self):
        # Only owned transient media; user imports and model download partials are never removed.
        if self.paths.temp.exists():
            for child in self.paths.temp.iterdir():
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)

    def prepare(self, jid, *, progress=lambda message, fraction: None, cancel=None):
        job = self.store.job(jid)
        if job["stage"] == "generate" and job["state"] == "awaiting_card_review":
            selected = [c for c in self.store.candidates(jid) if c.selected]
            drafts = self.store.drafts(jid)
            valid = bool(selected)
            for c in selected:
                draft = drafts.get(c.key)
                if draft is None or draft.generation_signature != generation_signature(c, job["title"]):
                    valid = False
                    break
                try:
                    draft.validate(c)
                except (UserError, ValueError):
                    valid = False
                    break
            if valid:
                return {"kind": "draft_review", "job_id": jid}
            self.store.update_job(jid, stage="preview", state="awaiting_confirmation", confirmed=None)
            return {"kind": "preview", "job_id": jid}
        if job["stage"] == "generate" and job["spec"].get("batch_cards") and job["confirmed"]:
            return self.generate(jid, progress=progress, cancel=cancel)
        if job["stage"] in ("preview", "generate"):
            self.store.update_job(
                jid, stage="preview", state="awaiting_confirmation", error=None, confirmed=None
            )
            return {"kind": "preview", "job_id": jid}
        folder = self.paths.temp / jid
        folder.mkdir(parents=True, exist_ok=True)
        self.store.update_job(jid, state="running", error=None)
        try:
            check_cancel(cancel)
            if job["stage"] == "analyze":
                segments = self.store.segments(jid)
            else:
                spec = job["spec"]
                progress("وارد کردن منبع…", -1)
                self.store.update_job(jid, stage="import")
                media_path = None
                if spec["kind"] in ("transcript", "text"):
                    if not self.store.segments(jid):
                        segments = read_transcript(Path(spec["path"]))
                        self.store.save_chunk(jid, 0, segments)
                elif spec["kind"] == "file":
                    media_path = Path(spec["path"])
                    if spec.get("transcript"):
                        if not self.store.segments(jid):
                            self.store.save_chunk(jid, 0, read_transcript(Path(spec["transcript"])))
                        media_path = None
                    else:
                        probe(media_path)
                        # Detect changed input before reusing checkpoints; hashed with bounded memory.
                        fingerprint = sha256(media_path, cancel)
                        if spec.get("fingerprint") and spec["fingerprint"] != fingerprint:
                            raise UserError("فایل از آخرین پردازش تغییر کرده؛ یک پردازش جدید بساز.")
                        if not spec.get("fingerprint"):
                            spec["fingerprint"] = fingerprint
                            self.store.update_spec(jid, spec)
                elif spec["kind"] == "url":
                    acquired = None
                    if spec.get("transcript_url") and not job["checkpoint"]:
                        try:
                            acquired = Resolver(folder).resolve(
                                spec["transcript_url"], progress=progress, cancel=cancel
                            )
                            if not acquired.segments:
                                acquired = None
                        except Cancelled:
                            raise
                        except UserError:
                            progress("متن عمومی این قسمت قابل‌خواندن نبود؛ دریافت فایل صوتی امتحان می‌شود…", -1)
                    if acquired is None:
                        acquired = Resolver(folder).resolve(spec["url"], progress=progress, cancel=cancel)
                    if acquired.episodes:
                        self.store.update_job(jid, state="awaiting_episode", title=acquired.title)
                        return {
                            "kind": "episodes",
                            "job_id": jid,
                            "episodes": [x.__dict__ for x in acquired.episodes],
                        }
                    if not spec.get("custom_title"):
                        self.store.update_job(jid, title=acquired.title)
                    if acquired.segments:
                        if not self.store.segments(jid):
                            self.store.save_chunk(jid, 0, acquired.segments)
                    else:
                        media_path = acquired.media_path
                        fingerprint = sha256(media_path, cancel)
                        if spec.get("fingerprint") and spec["fingerprint"] != fingerprint:
                            raise UserError("محتوای این لینک تغییر کرده؛ پردازش جدید بساز.")
                        spec["fingerprint"] = fingerprint
                        self.store.update_spec(jid, spec)
                else:
                    raise UserError("نوع ورودی شناخته نشد.")
                if media_path is not None:
                    self.store.update_job(jid, stage="transcribe")
                    if not self.models.ready("whisper-tiny"):
                        raise UserError(
                            "برای تبدیل صدا به متن، مدل گفتار را از تنظیمات دانلود کن؛ دانلود فقط با اجازهٔ تو انجام می‌شود."
                        )
                    progress("آماده‌سازی تبدیل گفتار محلی…", -1)
                    transcriber = Transcriber(
                        self.models.path("whisper-tiny"), hardware(self.paths.root)["threads"]
                    )
                    duration = probe(media_path)["duration"]
                    checkpoint = self.store.job(jid)["checkpoint"]
                    existing = self.store.segments(jid)
                    last_end = max((s.end or 0 for s in existing), default=0)
                    for chunk in iter_audio(media_path, resume_chunk=checkpoint, cancel=cancel):
                        progress(
                            f"تبدیل گفتار به متن — دقیقهٔ {int(chunk.start / 60)}",
                            chunk.start / duration if duration else -1,
                        )
                        segments = transcriber.transcribe(chunk, cancel=cancel, last_end=last_end)
                        if segments:
                            last_end = max(s.end or 0 for s in segments)
                        self.store.save_chunk(jid, chunk.index, segments)
                    del transcriber
                segments = self.store.segments(jid)
                if not segments:
                    raise UserError("گفتار انگلیسی قابل‌اعتماد پیدا نشد. فایل یا متن را بررسی کن.")
                self.store.update_job(jid, stage="analyze")
            progress("تحلیل واژه‌ها و سطح CEFR…", -1)
            candidates = self.analyze(
                jid, segments, job["minimum"], bool(job["include_unknown"]), progress, cancel
            )
            self.store.save_candidates(
                jid, candidates, preview=(job["minimum"], bool(job["include_unknown"]))
            )
            return {"kind": "preview", "job_id": jid}
        except Cancelled as exc:
            self.store.update_job(jid, state="cancelled", error=str(exc))
            raise
        except Exception as exc:
            self.store.update_job(
                jid,
                state="failed",
                error=str(exc) if isinstance(exc, UserError) else "خطای پردازش؛ دوباره تلاش کن.",
            )
            raise
        finally:
            # Runs on cancellation, network errors and successful preview. Startup handles process kills.
            shutil.rmtree(folder, ignore_errors=True)

    def select_episode(self, jid, episode):
        self.store.update_spec(
            jid,
            {
                **self.store.job(jid)["spec"],
                "kind": "url",
                "url": episode["url"],
                "transcript_url": episode.get("transcript_url", ""),
                "custom_title": True,
            },
        )
        self.store.update_job(jid, title=episode["title"], stage="import", state="pending", checkpoint=0)

    def refilter(self, jid, minimum, include_unknown, *, progress=lambda m, f: None, cancel=None):
        qualifies(None, minimum, include_unknown)
        self.store.update_job(jid, state="running", stage="analyze", confirmed=None)
        try:
            candidates = self.analyze(
                jid, self.store.segments(jid), minimum, include_unknown, progress, cancel
            )
            check_cancel(cancel)
            self.store.save_candidates(jid, candidates, preview=(minimum, include_unknown))
        except Exception as exc:
            self.store.update_job(
                jid,
                state="cancelled" if isinstance(exc, Cancelled) else "failed",
                error=str(exc) if isinstance(exc, UserError) else "بازتحلیل کامل نشد؛ دوباره تلاش کن.",
            )
            raise
        return {"kind": "preview", "job_id": jid}

    def analyze(self, jid, segments, minimum, include_unknown, progress, cancel):
        # Analyze all levels before restoring edits; a manual CEFR override can cross the filter.
        previous = self.store.candidate_edits(jid)
        legacy = {
            (old.item, old.sentence): old for old in previous.values() if not old.extra.get("origin_keys")
        }
        candidates = self.lexicon.extract(segments, "A1", True, progress, cancel)
        batch = self.store.job(jid)["spec"].get("batch_cards", False)
        enricher = Enricher(self.lexicon) if batch else None
        visible = []
        for c in candidates:
            check_cancel(cancel)
            origin = c.key
            old = previous.get(origin) or legacy.get((c.item, c.sentence))
            c.extra["origin_keys"] = [origin]
            if batch:
                c.selected = True
                rule = enricher.context.rule_for(c)
                if rule.get("definition"):
                    c.definition = rule["definition"]
                    c.sense_id = rule.get("sense_id") or f"context-glossary:{c.item}"
                    c.pos = rule.get("pos") or ("adjective" if c.item == "flat" else "verb")
                    c.ambiguous = False
                    c.extra["curated"] = False
                    c.level, c.classification = self.lexicon.classify(c.item, c.pos)
                    c.warnings = [warning for warning in c.warnings if not warning.startswith((
                        "معنیِ دقیق", "تعریف لغت‌نامه‌ای", "مثال مستقل",
                    ))]
            if old:
                if not batch or old.extra.get("batch_preview"):
                    c.selected = old.selected
                if not batch or any(k in old.extra for k in ("manual", "level_override")):
                    c.definition = old.definition
                    c.sense_id, c.pos, c.ambiguous = old.sense_id, old.pos, old.ambiguous
                    for key in ("manual", "curated", "dictionary_example", "level_override", "editorial_id"):
                        if key in old.extra:
                            c.extra[key] = old.extra[key]
                    c.level, c.classification = self.lexicon.classify(c.item, c.pos)
                    if "level_override" in c.extra:
                        c.level = c.extra["level_override"]
                        c.classification = "برآورد دستی کاربر؛ سطح تأییدشدهٔ لغت‌نامه نیست"
            if qualifies(c.level, minimum, include_unknown):
                if batch:
                    c.extra["batch_preview"] = True
                    c.extra["preview_persian"] = enricher.preview_meaning(c)
                visible.append(c)
        return merge_candidates(visible)

    def confirm(self, jid, candidates, title):
        job = self.store.job(jid)
        if job["stage"] != "preview" or job["state"] != "awaiting_confirmation":
            raise UserError("ابتدا پردازش و پیش‌نمایش این منبع باید کامل شود.")
        if not title.strip():
            raise UserError("نام مجموعه را وارد کن.")
        if job["spec"].get("batch_cards"):
            candidates = [c for c in candidates if qualifies(c.level, job["minimum"], job["include_unknown"])]
        if not any(c.selected for c in candidates):
            raise UserError("حداقل یک واژه انتخاب کن.")
        self.store.save_candidates(jid, candidates)
        self.store.update_job(
            jid, stage="generate", state="pending", confirmed=utcnow().isoformat(), title=title.strip()
        )

    def generate(
        self, jid, *, progress=lambda message, fraction: None, cancel=None, review_before_save=False
    ):
        job = self.store.job(jid)
        if job["stage"] != "generate" or not job["confirmed"]:
            raise UserError("ساخت کارت فقط پس از تأیید پیش‌نمایش انجام می‌شود.")
        self.store.update_job(jid, state="running", error=None)
        try:
            batch = job["spec"].get("batch_cards", False)
            enricher = self.create_enricher(batch, progress, cancel)
            candidates = self.store.candidates(jid)
            drafts = self.store.drafts(jid)
            selected = [c for c in candidates if c.selected]
            for i, candidate in enumerate(selected):
                check_cancel(cancel)
                progress(
                    f"ساخت کارت {i + 1} از {len(selected)} — {candidate.item}", i / max(1, len(selected))
                )
                # Persisted drafts are regenerated after edits, never silently reused with changed meanings.
                previous = drafts.get(candidate.key)
                signature = generation_signature(candidate, job["title"])
                if previous and previous.generation_signature == signature:
                    previous.validate(candidate)
                    continue
                build = enricher.generate_batch if batch else enricher.generate
                content = build(candidate, job["title"], cancel=cancel)
                content.generation_signature = signature
                self.store.save_draft(jid, candidate.key, content)
                drafts[candidate.key] = content
            check_cancel(cancel)
            if review_before_save and not batch:
                self.store.update_job(jid, state="awaiting_card_review", error=None)
                return {"kind": "draft_review", "job_id": jid}
            did = self.store.commit_deck(jid, candidates, drafts)
            return {
                "kind": "completed", "deck_id": did, "count": len(selected),
                "pending_answers": sum(drafts[c.key].answer_status == "pending" for c in selected),
            }
        except Cancelled as exc:
            self.store.update_job(jid, state="cancelled", error=str(exc))
            raise
        except Exception as exc:
            self.store.update_job(
                jid,
                state="failed",
                error=str(exc) if isinstance(exc, UserError) else "ساخت کارت متوقف شد؛ دوباره تلاش کن.",
            )
            raise

    def create_enricher(self, batch, progress, cancel):
        models = ("translate-hplt", "translate-en-fa") if batch else ("translate-en-fa",)
        engines = []
        for key in models:
            check_cancel(cancel)
            if self.models.ready(key):
                progress("بارگذاری مدل ترجمهٔ محلی…", -1)
                try:
                    engine = LocalTranslator(
                        self.models.path(key), hardware(self.paths.root)["threads"],
                        hplt=key == "translate-hplt",
                    )
                except (UserError, OSError, RuntimeError, ValueError):
                    if not batch:
                        raise
                    progress("مدل ترجمه آماده نشد. ساخت بسته با واژه‌نامه ادامه دارد.", -1)
                else:
                    engines.append(engine)
        enricher = Enricher(self.lexicon, engines[0] if engines else None)
        enricher.context = ContextTranslation(self.lexicon, engines)
        return enricher

    def edit_draft(self, jid, key, content):
        import hashlib
        from .domain import CardContent

        job = self.store.job(jid)
        if job["stage"] != "generate" or job["state"] != "awaiting_card_review":
            raise UserError("ابتدا آماده‌سازی کارت‌ها باید کامل شود.")
        rows = self.store.candidates(jid)
        candidate = next((c for c in rows if c.key == key and c.selected), None)
        if candidate is None or key not in self.store.drafts(jid):
            raise UserError("پیش‌نویس این کارت پیدا نشد؛ دوباره آماده‌سازی کن.")
        card = CardContent(**content)
        card.validate(candidate)
        if card.source_title != job["title"]:
            raise UserError("نام منبع در بازبینی کارت قابل تغییر نیست؛ به پیش‌نمایش منبع برگرد.")
        if card.definition != candidate.definition:
            meaning = " ".join(card.definition.casefold().split())
            candidate.sense_id = "manual:" + hashlib.sha256(meaning.encode()).hexdigest()[:20]
            candidate.extra["curated"] = False
            candidate.ambiguous = False
            card.usage_note = ""
        candidate.definition = card.definition
        candidate.extra["manual"] = {
            field: getattr(card, field)
            for field in (
                "definition",
                "persian",
                "contextual_meaning",
                "source_translation",
                "simple_example",
                "example_translation",
                "literal_english",
                "literal_persian",
            )
        }
        card.generation_signature = generation_signature(candidate, job["title"])
        card.provenance.append("User reviewed or edited this draft before deck creation")
        self.store.save_reviewed_draft(jid, key, candidate, card)
        return candidate.key

    def save_reviewed_deck(self, jid, *, acknowledged=False, progress=lambda m, f: None, cancel=None):
        job = self.store.job(jid)
        if not acknowledged or job["stage"] != "generate" or job["state"] != "awaiting_card_review":
            raise UserError("ابتدا بازبینی معنی‌ها و ترجمه‌های کارت‌ها را تأیید کن.")
        candidates = self.store.candidates(jid)
        drafts = self.store.drafts(jid)
        for c in candidates:
            if not c.selected:
                continue
            check_cancel(cancel)
            draft = drafts.get(c.key)
            if draft is None or draft.generation_signature != generation_signature(c, job["title"]):
                raise UserError("یکی از کارت‌ها پس از تغییر ورودی آماده نشده؛ دوباره آماده‌سازی کن.")
            draft.validate(c)
        check_cancel(cancel)
        did = self.store.commit_deck(jid, candidates, drafts)
        return {"kind": "completed", "deck_id": did}
