"""Optional live public-provider smoke checks. No private media or API keys."""

import argparse
import json
import tempfile
import time
from pathlib import Path

from vocabcast.acquisition import Resolver

parser = argparse.ArgumentParser()
parser.add_argument("--report", type=Path, required=True)
args = parser.parse_args()
cases = [
    ("direct-public-wav", "https://raw.githubusercontent.com/ggerganov/whisper.cpp/master/samples/jfk.wav"),
    ("public-podcast-rss", "https://feeds.npr.org/510289/podcast.xml"),
    ("public-podcast-rss-second", "https://feeds.twit.tv/sn.xml"),
    ("youtube-public-captions", "https://www.youtube.com/watch?v=arj7oStGLkU"),
]
result = []
for kind, url in cases:
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as directory:
        row = {"provider_test": kind, "url": url}
        try:
            acquired = Resolver(Path(directory)).resolve(url)
            row.update(
                {
                    "outcome": "success",
                    "title": acquired.title,
                    "segments": len(acquired.segments),
                    "episodes": len(acquired.episodes),
                    "media_received": bool(acquired.media_path),
                }
            )
        except Exception as exc:
            row.update({"outcome": "unavailable", "message": str(exc)})
        row["elapsed_seconds"] = round(time.monotonic() - started, 2)
        result.append(row)
args.report.parent.mkdir(parents=True, exist_ok=True)
args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
print(json.dumps(result, ensure_ascii=False, indent=2))
