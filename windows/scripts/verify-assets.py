import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
manifest = json.loads((root / "packaging/assets-manifest.json").read_text(encoding="utf8"))
for item in manifest:
    path = root / item["path"]
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != item["sha256"]:
        raise SystemExit("Resource checksum mismatch: " + item["path"])
print(f"Verified {len(manifest)} bundled linguistic and media resources.")
