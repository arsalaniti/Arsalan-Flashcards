from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np

from .domain import Segment, UserError
from .models import check_cancel

SUPPORTED = {".wav", ".mp3", ".mp4", ".mkv", ".m4a", ".ogg", ".flac", ".webm", ".aac", ".mov"}
RATE = 16000


@dataclass
class AudioChunk:
    index: int
    start: float
    samples: np.ndarray


def probe(path: Path):
    path = Path(path)
    if not path.is_file():
        raise UserError("فایل رسانه پیدا نشد؛ شاید جابه‌جا شده باشد.")
    if path.suffix.lower() not in SUPPORTED:
        raise UserError("این نوع فایل پشتیبانی نمی‌شود. MP3، WAV، MP4 یا MKV انتخاب کن.")
    try:
        with av.open(str(path)) as container:
            if not container.streams.audio:
                raise UserError("این فایل صدایی ندارد.")
            stream = container.streams.audio[0]
            duration = (
                float(stream.duration * stream.time_base)
                if stream.duration
                else (container.duration / av.time_base if container.duration else None)
            )
            if duration is not None and duration <= 0:
                raise UserError("صدای فایل خالی است.")
            origin = float(container.start_time / av.time_base) if container.start_time is not None else 0.0
            stream_start = (
                float(stream.start_time * stream.time_base) if stream.start_time is not None else origin
            )
            return {
                "duration": duration,
                "codec": stream.codec_context.name,
                "timeline_origin": origin,
                "start_offset": max(0.0, stream_start - origin),
            }
    except (av.FFmpegError, OSError) as exc:
        raise UserError("فایل خراب است یا کُدک آن قابل‌خواندن نیست. نسخهٔ سالم فایل را امتحان کن.") from exc


def iter_audio(path: Path, *, chunk_seconds=60, resume_chunk=0, cancel=None):
    """Bounded PCM memory. Resume decodes/discards previous compressed frames without inference.

    Carries one second of acoustic overlap to avoid clipping boundary words. Chunk indexes and
    starts are deterministic, including after a restart. No expanded audio is written to disk.
    """
    info = probe(path)
    start_offset = info["start_offset"]
    size = int(chunk_seconds * RATE)
    if size < RATE * 2:
        raise ValueError("Chunk too small")
    overlap = RATE
    buffer = np.empty(size + overlap, dtype=np.float32)
    filled = 0
    index = 0
    heard = False

    def accept(samples):
        nonlocal filled, index, heard
        cursor = 0
        heard = heard or bool(samples.size)
        while cursor < samples.size:
            length = min(buffer.size - filled, samples.size - cursor)
            buffer[filled : filled + length] = samples[cursor : cursor + length]
            filled += length
            cursor += length
            if filled == buffer.size:
                if index >= resume_chunk:
                    yield AudioChunk(index, float(index * chunk_seconds + start_offset), buffer.copy())
                buffer[:overlap] = buffer[size : size + overlap]
                filled = overlap
                index += 1

    try:
        with av.open(str(path)) as container:
            resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
            produced_samples = 0

            def accept_timed(frame):
                nonlocal produced_samples
                samples = frame.to_ndarray().reshape(-1).astype(np.float32) / 32768.0
                if frame.time is not None:
                    target_sample = round((frame.time - info["timeline_origin"] - start_offset) * RATE)
                    difference = target_sample - produced_samples
                    if difference > RATE // 100:
                        # Preserve real timeline gaps without allocating a gap-sized array.
                        while difference > 0:
                            check_cancel(cancel)
                            amount = min(difference, RATE)
                            yield from accept(np.zeros(amount, dtype=np.float32))
                            produced_samples += amount
                            difference -= amount
                    elif difference < -(RATE // 100):
                        samples = samples[min(len(samples), -difference) :]
                yield from accept(samples)
                produced_samples += len(samples)

            for raw in container.decode(audio=0):
                check_cancel(cancel)
                for frame in resampler.resample(raw):
                    yield from accept_timed(frame)
            for frame in resampler.resample(None):
                yield from accept_timed(frame)
            while filled:
                if index >= resume_chunk:
                    yield AudioChunk(
                        index, float(index * chunk_seconds + start_offset), buffer[:filled].copy()
                    )
                remaining = max(0, filled - size)
                if remaining:
                    buffer[:remaining] = buffer[size:filled]
                filled = remaining
                index += 1
    except (av.FFmpegError, OSError) as exc:
        raise UserError("خواندن صدا در میانهٔ فایل متوقف شد. فایل را بررسی کن؛ متن قبلی محفوظ است.") from exc
    if not heard:
        raise UserError("صدای قابل‌خواندن پیدا نشد.")


class Transcriber:
    def __init__(self, model_path: Path, threads=2):
        from faster_whisper import WhisperModel

        # A local directory and local_files_only prevent implicit model downloads.
        self.model = WhisperModel(
            str(model_path),
            device="cpu",
            compute_type="int8",
            cpu_threads=threads,
            num_workers=1,
            local_files_only=True,
        )

    def transcribe(self, chunk: AudioChunk, *, cancel=None, last_end=0) -> list[Segment]:
        check_cancel(cancel)
        if chunk.samples.size == 0 or float(np.max(np.abs(chunk.samples))) < 0.0005:
            return []
        result, info = self.model.transcribe(
            chunk.samples,
            language=None,
            beam_size=3,
            vad_filter=True,
            condition_on_previous_text=False,
            word_timestamps=True,
        )
        if info.language != "en" and info.language_probability > 0.7:
            raise UserError("این بخش انگلیسی تشخیص داده نشد. متن انگلیسی وارد کن یا فایل را بررسی کن.")
        segments = []
        for item in result:
            check_cancel(cancel)
            start, end = chunk.start + item.start, chunk.start + item.end
            if end <= last_end + 0.05 or item.no_speech_prob > 0.8 or not item.text.strip():
                continue
            text = item.text.strip()
            if start < last_end and item.words:
                words = [w for w in item.words if chunk.start + w.end > last_end + 0.05]
                if not words:
                    continue
                text = "".join(w.word for w in words).strip()
                start = chunk.start + words[0].start
            confidence = float(np.exp(min(0, item.avg_logprob)))
            segments.append(Segment(text, start, end, confidence, "local Whisper ASR"))
        return segments
