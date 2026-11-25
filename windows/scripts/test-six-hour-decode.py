"""Generate silence with bounded RAM, then measure six-hour streaming decode.

This tests the decoder and timeline only, not six hours of speech recognition.
"""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

import av
import numpy as np

parser = argparse.ArgumentParser()
parser.add_argument("--report", type=Path, required=True)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="vocabcast-six-hour-") as directory:
    source = Path(directory) / "synthetic-silence.flac"
    with av.open(str(source), "w") as output:
        stream = output.add_stream("flac", rate=16000)
        stream.layout = "mono"
        for second in range(6 * 3600 + 60):
            frame = av.AudioFrame.from_ndarray(
                np.zeros((1, 16000), dtype=np.int16), format="s16", layout="mono"
            )
            frame.sample_rate = 16000
            frame.pts = second * 16000
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
    subprocess.run(
        [
            sys.executable,
            str(root / "scripts/test-long-decode.py"),
            "--input",
            str(source),
            "--report",
            str(args.report.resolve()),
        ],
        check=True,
        cwd=root,
    )
