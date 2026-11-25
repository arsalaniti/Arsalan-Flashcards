import threading
import wave
from pathlib import Path

import numpy as np
import pytest

from vocabcast.config import ASSETS
from vocabcast.domain import Cancelled, UserError
from vocabcast.media import RATE, iter_audio, probe
from vocabcast.transcripts import parse_text


@pytest.mark.parametrize("ext", ["mp3", "wav", "mp4", "mkv"])
def test_actual_supported_containers_decode_without_ffmpeg_process(ext):
    path = ASSETS / "smoke" / ("jfk." + ext)
    info = probe(path)
    chunks = list(iter_audio(path))
    assert 10 < info["duration"] < 13
    assert len(chunks) == 1
    assert chunks[0].samples.dtype == np.float32
    assert chunks[0].samples.size > RATE * 10


def test_audio_start_offset_is_kept_on_video_timeline():
    path = Path(__file__).parent / "fixtures/jfk-audio-offset.mp4"
    first = next(iter_audio(path))
    assert abs(first.start - 2.0) < 0.1
    assert first.samples.size > RATE * 10


def test_real_timestamp_gap_is_preserved_as_bounded_silence():
    path = Path(__file__).parent / "fixtures/jfk-timeline-gap.mkv"
    chunks = list(iter_audio(path))
    assert len(chunks) == 1
    assert abs(len(chunks[0].samples) / RATE - 13.0) < 0.02
    assert float(np.max(np.abs(chunks[0].samples[int(5.2 * RATE) : int(6.8 * RATE)]))) < 0.0001


def test_empty_corrupt_unsupported_and_no_audio(tmp_path):
    corrupt = tmp_path / "bad.mp3"
    corrupt.write_bytes(b"corrupted media")
    with pytest.raises(UserError):
        probe(corrupt)
    with pytest.raises(UserError):
        probe(tmp_path / "missing.wav")
    unsupported = tmp_path / "notaudio.exe"
    unsupported.write_bytes(b"x")
    with pytest.raises(UserError):
        probe(unsupported)


def test_chunked_processing_resumes_without_full_pcm_buffer(tmp_path):
    path = tmp_path / "long.wav"
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(RATE)
        one_second = np.zeros(RATE, dtype="int16").tobytes()
        for _ in range(185):
            output.writeframesraw(one_second)
    chunks = list(iter_audio(path))
    assert [x.start for x in chunks] == [0, 60, 120, 180]
    assert max(x.samples.nbytes for x in chunks) <= 61 * RATE * 4
    resumed = list(iter_audio(path, resume_chunk=2))
    assert [x.index for x in resumed] == [2, 3]
    assert np.array_equal(resumed[0].samples, chunks[2].samples)


def test_cancellation_is_safe():
    event = threading.Event()
    event.set()
    with pytest.raises(Cancelled):
        list(iter_audio(ASSETS / "smoke/jfk.wav", cancel=event))


def test_srt_vtt_unicode_and_real_timestamps():
    srt = "1\n00:00:12,500 --> 00:00:14,250\nThis is evidence.\n\n2\n00:00:15,000 --> 00:00:18,000\nLearning helps.\n"
    rows = parse_text(srt, "srt")
    assert [s.start for s in rows] == [12.5, 15]
    assert rows[0].text == "This is evidence."
    vtt = "WEBVTT\n\n00:00.000 --> 00:01.000\nHello world\n\n00:00.500 --> 00:02.000\nworld again\n"
    assert [s.text for s in parse_text(vtt, "vtt")] == ["Hello world", "again"]
    persian = parse_text("یادداشت شخصی\n\nEnglish text.")
    assert persian[0].start is None
    assert persian[0].text == "یادداشت شخصی"


def test_incomplete_transcript_is_never_labeled_complete():
    with pytest.raises(UserError):
        parse_text("WEBVTT\n\nnot a timestamp", "vtt")
    with pytest.raises(UserError):
        parse_text("", "txt")
    with pytest.raises(UserError):
        parse_text("1\n00:01.000 --> 00:00.000\nText", "srt")
