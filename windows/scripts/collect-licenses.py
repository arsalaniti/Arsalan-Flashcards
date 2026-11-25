"""Copy installed dependency notices into the bundle; never downloads code or installs software."""

import importlib.metadata as metadata
import json
import re
import shutil
import platform
import sys
from pathlib import Path

import av

root = Path(__file__).resolve().parents[1]
target = root / "licenses" / "installed-distributions"
if target.exists():
    shutil.rmtree(target)
target.mkdir(parents=True, exist_ok=True)
names = sorted({d.metadata["Name"] for d in metadata.distributions() if d.metadata.get("Name")})
index = []
for name in names:
    distribution = metadata.distribution(name)
    copied = []
    for file in distribution.files or []:
        path = Path(distribution.locate_file(file))
        if not path.is_file() or path.suffix in (".pyc", ".pyd", ".so", ".dll"):
            continue
        if not re.search(r"(?i)(license|licence|copying|thirdpartynotices|notice\.txt)", str(file)):
            continue
        if path.stat().st_size > 5 * 1024**2:
            continue
        out = target / name / str(file).replace("..", "parent")
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, out)
        copied.append(str(out.relative_to(root)))
    index.append(
        {
            "name": name,
            "version": distribution.version,
            "license": distribution.metadata.get("License-Expression")
            or distribution.metadata.get("License"),
            "homepage": distribution.metadata.get("Home-page"),
            "included_notices": copied,
        }
    )
(target / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf8")
release = root / "release"
release.mkdir(exist_ok=True)
(release / "build-environment.json").write_text(
    json.dumps(
        {
            "platform": platform.platform(),
            "python": sys.version,
            "inventory_scope": "All installed build-environment distributions; includes build tools not shipped as app dependencies",
            "distributions": index,
            "ffmpeg_library_versions": av.library_versions,
            "binary_license_review": "Bundled notices collected; third-party corresponding-source obligations still require a public-distribution audit",
        },
        ensure_ascii=False,
        indent=2,
    ),
    encoding="utf8",
)
print(f"Collected notices for {len(index)} installed distributions.")
