import hashlib
import http.server
import threading

import pytest

from vocabcast.acquisition import Resolver, provider, validate_url
from vocabcast.domain import UserError
from vocabcast.models import ModelManager


@pytest.fixture
def server():
    payload = b"test-model-bytes-for-integrity" * 200
    ranges = []
    dropped = [False]

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/captions.vtt":
                content = b"WEBVTT\n\n00:02.000 --> 00:05.000\nWe need reliable evidence.\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/vtt")
                self.end_headers()
                self.wfile.write(content)
                return
            if self.path == "/audio.wav":
                from vocabcast.config import ASSETS

                content = (ASSETS / "smoke/jfk.wav").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            if self.path == "/missing":
                self.send_error(404)
                return
            if self.path == "/feed":
                content = b'<rss><channel><title>Public podcast</title><item><title>First lesson</title><enclosure url="/audio.mp3" type="audio/mpeg"/></item></channel></rss>'
                self.send_response(200)
                self.send_header("Content-Type", "application/rss+xml")
                self.end_headers()
                self.wfile.write(content)
                return
            offset = int(self.headers.get("Range", "bytes=0-").split("=")[-1].split("-")[0])
            ranges.append(offset)
            self.send_response(206 if offset else 200)
            self.send_header("Content-Length", str(len(payload) - offset))
            if offset:
                self.send_header("Content-Range", f"bytes {offset}-{len(payload) - 1}/{len(payload)}")
            self.end_headers()
            if self.path == "/drop-once" and not dropped[0]:
                import socket

                dropped[0] = True
                self.wfile.write(payload[offset : offset + 200])
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_WR)
                self.close_connection = True
                return
            self.wfile.write(payload[offset:])

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}", payload, ranges
    finally:
        httpd.shutdown()
        thread.join()
        httpd.server_close()


def catalog(url, payload):
    return {
        "models": {
            "tiny": {
                "revision": "test-revision",
                "files": [
                    {
                        "name": "model.bin",
                        "size": len(payload),
                        "sha256": hashlib.sha256(payload).hexdigest(),
                        "url": url,
                    }
                ],
            }
        }
    }


def test_verifying_installed_model_needs_only_safety_margin(tmp_path, server, monkeypatch):
    from collections import namedtuple
    from vocabcast import models

    url, payload, _ = server
    manager = ModelManager(tmp_path, catalog(url + "/model", payload))
    manager.install("tiny", consent=True)
    disk = namedtuple("Disk", "total used free")
    monkeypatch.setattr(models.shutil, "disk_usage", lambda path: disk(10**9, 0, 100 * 1024**2 + 1))
    manager.install("tiny", consent=True)
    assert manager.ready("tiny")


def test_model_download_needs_consent_and_verifies_integrity(tmp_path, server):
    url, payload, _ = server
    manager = ModelManager(tmp_path, catalog(url + "/model", payload))
    with pytest.raises(UserError, match="اجازه"):
        manager.install("tiny")
    manager.install("tiny", consent=True)
    assert manager.ready("tiny")
    assert (manager.path("tiny") / "model.bin").read_bytes() == payload


def test_partial_model_download_resumes_by_range(tmp_path, server):
    url, payload, ranges = server
    manager = ModelManager(tmp_path, catalog(url + "/model", payload))
    folder = manager.path("tiny")
    folder.mkdir()
    (folder / "model.bin.part").write_bytes(payload[:123])
    manager.install("tiny", consent=True)
    assert ranges == [123]
    assert manager.ready("tiny")


def test_actual_connection_drop_recovers_without_activating_partial_model(tmp_path, server):
    url, payload, ranges = server
    manager = ModelManager(tmp_path, catalog(url + "/drop-once", payload))
    folder = manager.path("tiny")
    folder.mkdir()
    (folder / "model.bin.part").write_bytes(payload[:123])
    with pytest.raises(UserError, match="قطع"):
        manager.install("tiny", consent=True)
    assert not manager.ready("tiny")
    manager.install("tiny", consent=True)
    assert manager.ready("tiny")
    assert ranges == [123, 123]


def test_bad_hash_and_network_failure_never_activate_model(tmp_path, server):
    url, payload, _ = server
    data = catalog(url + "/model", payload)
    data["models"]["tiny"]["files"][0]["sha256"] = "0" * 64
    manager = ModelManager(tmp_path, data)
    with pytest.raises(UserError, match="سالم"):
        manager.install("tiny", consent=True)
    assert not manager.ready("tiny")
    manager = ModelManager(tmp_path, catalog(url + "/missing", payload))
    with pytest.raises(UserError):
        manager.install("tiny", consent=True)
    assert not manager.ready("tiny")


def test_low_disk_failure_is_clear(tmp_path, server, monkeypatch):
    from collections import namedtuple
    import vocabcast.models as models

    Disk = namedtuple("Disk", "total used free")
    monkeypatch.setattr(models.shutil, "disk_usage", lambda path: Disk(100, 99, 1))
    url, payload, _ = server
    manager = ModelManager(tmp_path, catalog(url + "/model", payload))
    with pytest.raises(UserError, match="فضای"):
        manager.install("tiny", consent=True)
    assert not manager.ready("tiny")


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not a url",
        "file:///etc/passwd",
        "https://",
        "https://user:password@example.org/a",
        "http://example.org:bad/",
    ],
)
def test_invalid_urls_rejected(url):
    with pytest.raises(UserError):
        validate_url(url)


def test_providers_are_not_claimed_universally_supported(tmp_path, server):
    assert provider("https://youtu.be/abcdefghijk") == "youtube"
    assert provider("https://www.youtube.com/watch?v=abcdefghijk") == "youtube"
    assert provider("https://castbox.fm/episode/test") == "castbox"
    assert provider("https://youtube.com.evil.example/video") == "public"
    with pytest.raises(UserError, match="Spotify"):
        Resolver(tmp_path).resolve("https://open.spotify.com/episode/example")
    url, _, _ = server
    feed = Resolver(tmp_path).resolve(url + "/feed")
    assert feed.episodes[0].title == "First lesson"
    assert feed.episodes[0].url == url + "/audio.mp3"


def test_rss_selected_title_survives_direct_subtitle_acquisition(pipeline, server):
    url, _, _ = server
    jid = pipeline.store.new_job("Feed", {"kind": "url", "url": url + "/feed"})
    pipeline.select_episode(
        jid,
        {
            "title": "A readable episode title",
            "url": url + "/audio.wav",
            "transcript_url": url + "/captions.vtt",
        },
    )
    pipeline.prepare(jid)
    assert pipeline.store.job(jid)["title"] == "A readable episode title"
    assert pipeline.store.job(jid)["stage"] == "preview"
    assert pipeline.store.segments(jid)[0].start == 2.0
    assert pipeline.store.decks() == []


def test_failed_podcast_transcript_falls_back_to_actual_audio(pipeline, server):
    url, _, _ = server
    jid = pipeline.store.new_job("Feed", {"kind": "url", "url": url + "/feed"})
    pipeline.select_episode(
        jid, {"title": "Podcast episode", "url": url + "/audio.wav", "transcript_url": url + "/missing"}
    )
    with pytest.raises(UserError, match="مدل"):
        pipeline.prepare(jid)
    assert pipeline.store.job(jid)["stage"] == "transcribe"
    assert pipeline.store.job(jid)["title"] == "Podcast episode"
    assert not list(pipeline.paths.temp.iterdir())
