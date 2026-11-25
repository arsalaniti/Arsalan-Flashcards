"""Measure real streaming decode; this does not run or benchmark speech recognition."""

import argparse
import json
import time
from pathlib import Path

import psutil

from vocabcast.media import RATE, iter_audio, probe

parser = argparse.ArgumentParser()
parser.add_argument("--input", type=Path, required=True)
parser.add_argument("--report", type=Path, required=True)
args = parser.parse_args()
start = time.monotonic()
process = psutil.Process()
before = process.memory_info().rss
peak = before
count = maximum = 0
for chunk in iter_audio(args.input):
    count += 1
    maximum = max(maximum, len(chunk.samples))
    peak = max(peak, process.memory_info().rss)
report = {
    "test": "real streaming decoder only; not a speech recognition benchmark",
    "duration_seconds": probe(args.input)["duration"],
    "chunks": count,
    "maximum_pcm_chunk_bytes": maximum * 4,
    "peak_rss_bytes": peak,
    "rss_growth_bytes": peak - before,
    "elapsed_seconds": round(time.monotonic() - start, 2),
    "passed": count > 0 and maximum <= 61 * RATE,
}
args.report.parent.mkdir(parents=True, exist_ok=True)
args.report.write_text(json.dumps(report, indent=2), encoding="utf8")
print(json.dumps(report, indent=2))
raise SystemExit(0 if report["passed"] else 1)
