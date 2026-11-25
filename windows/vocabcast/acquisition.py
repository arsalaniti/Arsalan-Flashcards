from __future__ import annotations

import shutil
import uuid
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import requests
from defusedxml import ElementTree

from .domain import Cancelled, Segment, UserError
from .media import SUPPORTED
from .models import check_cancel
from .transcripts import parse_text


def validate_url(url: str) -> str:
    try:
        parsed = urlparse(url.strip())
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("Not public HTTP URL")
        _ = parsed.port
    except ValueError as exc:
        raise UserError("لینک معتبر http یا https وارد کن؛ لینک نباید نام کاربری یا رمز داشته باشد.") from exc
    return url.strip()


def provider(url):
    host = (urlparse(url).hostname or "").lower()
    if host in ("youtu.be", "youtube.com", "www.youtube.com", "m.youtube.com", "www.youtube-nocookie.com"):
        return "youtube"
    if host == "spotify.com" or host.endswith(".spotify.com"):
        return "spotify"
    if host == "castbox.fm" or host.endswith(".castbox.fm"):
        return "castbox"
    return "public"


@dataclass
class Episode:
    title: str
    url: str
    transcript_url: str = ""
    transcript_type: str = ""


@dataclass
class Acquired:
    title: str
    segments: list[Segment] = field(default_factory=list)
    media_path: Path | None = None
    episodes: list[Episode] = field(default_factory=list)


class Discovery(HTMLParser):
    def __init__(self):
        super().__init__()
        self.feeds = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "link" and values.get("type") in ("application/rss+xml", "application/atom+xml"):
            if values.get("href"):
                self.feeds.append(values["href"])


class Resolver:
    """No logins, media decryption, bypass proxies or platform media scraping."""

    def __init__(self, temp: Path):
        self.temp = Path(temp)
        self.temp.mkdir(parents=True, exist_ok=True)

    def resolve(self, url, *, progress=lambda message, fraction: None, cancel=None) -> Acquired:
        url = validate_url(url)
        kind = provider(url)
        if kind == "spotify":
            raise UserError(
                "دریافت مستقیم از Spotify در این نسخه پشتیبانی نمی‌شود. فایل مجاز، متن یا RSS رسمی پادکست را وارد کن."
            )
        if kind == "youtube":
            return self.youtube(url, cancel)
        try:
            with requests.get(
                url, stream=True, timeout=(15, 40), headers={"User-Agent": "VocabCast/0.2"}
            ) as r:
                r.raise_for_status()
                mime = r.headers.get("Content-Type", "").split(";")[0].lower()
                suffix = Path(urlparse(r.url).path).suffix.lower()
                if suffix in SUPPORTED or mime.startswith(("audio/", "video/")):
                    extension = (
                        suffix if suffix in SUPPORTED else (".mp4" if mime.startswith("video/") else ".mp3")
                    )
                    path = self.download(r, extension, progress, cancel)
                    return Acquired(unquote(Path(urlparse(url).path).stem) or "Online media", media_path=path)
                data = bytearray()
                for block in r.iter_content(65536):
                    check_cancel(cancel)
                    data.extend(block)
                    if len(data) > 32 * 1024**2:
                        raise UserError("این پاسخ یک متن یا RSS معمولی نیست؛ لینک مستقیم رسانه را وارد کن.")
                text = bytes(data).decode("utf-8-sig")
            if suffix in (".txt", ".srt", ".vtt") or mime in (
                "text/plain",
                "text/vtt",
                "application/x-subrip",
            ):
                ext = suffix[1:] if suffix else ("vtt" if mime == "text/vtt" else "txt")
                return Acquired(unquote(Path(urlparse(url).path).stem), segments=parse_text(text, ext))
            if "<rss" in text[:1000] or "<feed" in text[:1000]:
                return self.rss(text, url)
            discovery = Discovery()
            discovery.feed(text)
            if discovery.feeds:
                feed_url = urljoin(url, discovery.feeds[0])
                if feed_url != url:
                    # Only one discovery hop; no cyclic recursion on arbitrary pages.
                    response = requests.get(validate_url(feed_url), timeout=(15, 30))
                    response.raise_for_status()
                    return self.rss(response.text, feed_url)
            if kind == "castbox":
                raise UserError(
                    "در این صفحهٔ Castbox، RSS عمومی پیدا نشد. RSS رسمی، لینک مستقیم فایل یا متن را وارد کن."
                )
            raise UserError(
                "این صفحه فایل یا متن عمومی قابل‌دریافت ندارد. لینک مستقیم رسانه، RSS یا فایل محلی را امتحان کن."
            )
        except requests.RequestException as exc:
            raise UserError(
                "لینک قابل‌دریافت نیست یا ارتباط قطع شد. اتصال و عمومی‌بودن لینک را بررسی کن."
            ) from exc
        except UnicodeError as exc:
            raise UserError("پاسخ لینک به‌عنوان متن انگلیسی قابل‌خواندن نیست؛ فایل محلی را انتخاب کن.") from exc

    def download(self, response, extension, progress, cancel):
        path = self.temp / (str(uuid.uuid4()) + extension)
        total = int(response.headers.get("Content-Length", "0") or 0)
        written = 0
        try:
            if total and shutil.disk_usage(self.temp).free < total + 100 * 1024**2:
                raise UserError("فضای خالی برای فایل موقت کافی نیست.")
            with path.open("wb") as target:
                for block in response.iter_content(1024 * 256):
                    check_cancel(cancel)
                    if shutil.disk_usage(self.temp).free < len(block) + 32 * 1024**2:
                        raise UserError("فضای دیسک در حال تمام‌شدن است؛ دانلود متوقف شد.")
                    target.write(block)
                    written += len(block)
                    progress(f"دریافت موقت رسانه — {written // 1024**2} MB", written / total if total else -1)
            if not written or (total and written != total):
                raise UserError("دریافت رسانه کامل نشد. دوباره تلاش کن.")
            return path
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    def rss(self, text, base_url):
        try:
            root = ElementTree.fromstring(text)
        except Exception as exc:
            raise UserError("RSS معتبر نیست. آدرس فید رسمی پادکست را وارد کن.") from exc
        title = root.findtext("channel/title") or root.findtext("{*}title") or "Podcast"
        episodes = []
        for item in root.findall(".//item") + root.findall("{*}entry"):
            name = item.findtext("title") or item.findtext("{*}title") or "Episode"
            enclosure = item.find("enclosure")
            media_url = enclosure.get("url", "") if enclosure is not None else ""
            if not media_url:
                link = next((x for x in item.findall("{*}link") if x.get("rel") == "enclosure"), None)
                media_url = link.get("href", "") if link is not None else ""
            if not media_url:
                continue
            transcript = item.find("{https://podcastindex.org/namespace/1.0}transcript")
            transcript_url = transcript.get("url", "") if transcript is not None else ""
            transcript_type = transcript.get("type", "") if transcript is not None else ""
            episodes.append(
                Episode(
                    name,
                    urljoin(base_url, media_url),
                    urljoin(base_url, transcript_url) if transcript_url else "",
                    transcript_type,
                )
            )
        if not episodes:
            raise UserError("در این فید فایل صوتی عمومی پیدا نشد.")
        return Acquired(title, episodes=episodes)

    def youtube(self, url, cancel):
        parsed = urlparse(url)
        if parsed.hostname == "youtu.be":
            video_id = parsed.path.strip("/").split("/")[0]
        elif parsed.path.startswith(("/shorts/", "/embed/", "/live/")):
            video_id = parsed.path.split("/")[2]
        else:
            video_id = parse_qs(parsed.query).get("v", [""])[0]
        import re

        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            raise UserError("لینک یک ویدیوی مشخص YouTube را وارد کن.")
        check_cancel(cancel)
        try:
            from youtube_transcript_api import YouTubeTranscriptApi

            session = requests.Session()
            original_request = session.request

            def bounded_request(*args, **kwargs):
                kwargs.setdefault("timeout", (15, 30))
                return original_request(*args, **kwargs)

            session.request = bounded_request
            fetched = YouTubeTranscriptApi(http_client=session).fetch(
                video_id, languages=["en", "en-US", "en-GB"]
            )
            check_cancel(cancel)
            title = "YouTube — " + video_id
            try:
                r = requests.get(
                    "https://www.youtube.com/oembed", params={"url": url, "format": "json"}, timeout=10
                )
                if r.ok:
                    title = r.json().get("title", title)
            except (requests.RequestException, ValueError):
                pass
            automatic = getattr(fetched, "is_generated", True)
            segments = [
                Segment(
                    x.text,
                    x.start,
                    x.start + x.duration,
                    confidence=None,
                    origin="YouTube automatic captions" if automatic else "YouTube manual captions",
                    passage=i + 1,
                )
                for i, x in enumerate(fetched)
                if x.text.strip()
            ]
            if not segments:
                raise ValueError("Empty transcript")
            return Acquired(title, segments=segments)
        except Cancelled:
            raise
        except Exception as exc:
            raise UserError(
                "زیرنویس عمومی انگلیسی این ویدیو در دسترس نیست یا YouTube درخواست را محدود کرده. فایل SRT/VTT، متن یا رسانهٔ مجاز را وارد کن."
            ) from exc
