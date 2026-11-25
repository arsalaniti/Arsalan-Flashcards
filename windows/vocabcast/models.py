from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from pathlib import Path

import psutil
import requests

from .config import ASSETS
from .domain import Cancelled, UserError


def check_cancel(cancel: threading.Event | None) -> None:
    if cancel and cancel.is_set():
        raise Cancelled()


def sha256(path: Path, cancel=None) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            check_cancel(cancel)
            h.update(block)
    return h.hexdigest()


def hardware(root: Path) -> dict:
    import platform

    result = {
        "cpu": platform.processor() or platform.machine(),
        "cores": os.cpu_count() or 1,
        "ram_available": psutil.virtual_memory().available,
        "ram_total": psutil.virtual_memory().total,
        "disk_free": shutil.disk_usage(root).free,
        "gpu": "CPU — سازگار با پردازش محلی",
        "threads": max(1, min(4, (os.cpu_count() or 2) - 1)),
    }
    try:
        import ctranslate2

        count = ctranslate2.get_cuda_device_count()
        result["gpu"] = f"{count} CUDA device(s); MVP uses CPU" if count else result["gpu"]
        result["compute_types"] = sorted(ctranslate2.get_supported_compute_types("cpu"))
    except Exception:
        result["compute_types"] = []
    result["acceleration"] = "CPU int8"
    result["gpu_detection"] = "CUDA only; integrated/non-CUDA GPUs are not assessed"
    result["memory_warning"] = result["ram_available"] < 2 * 1024**3
    if result["memory_warning"]:
        result["threads"] = 1
    return result


class ModelManager:
    """Only pinned, integrity-checked, non-executable model files are downloaded."""

    def __init__(self, root: Path, catalog=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.catalog = catalog or json.loads((ASSETS / "model_catalog.json").read_text(encoding="utf8"))

    def path(self, key):
        if key not in self.catalog["models"]:
            raise ValueError("Unknown model")
        return self.root / key

    def size(self, key):
        return sum(f["size"] for f in self.catalog["models"][key]["files"])

    def ready(self, key):
        folder = self.path(key)
        spec = self.catalog["models"][key]
        try:
            marker_path = folder / "verified.json"
            marker = json.loads(marker_path.read_text())
            if marker["revision"] != spec["revision"]:
                return False
            for f in spec["files"]:
                stat = (folder / f["name"]).stat()
                if stat.st_size != f["size"]:
                    return False
                recorded = marker.get("files", {}).get(f["name"])
                if recorded is not None and recorded != stat.st_mtime_ns:
                    return False
                if recorded is None and stat.st_mtime_ns > marker_path.stat().st_mtime_ns:
                    return False
            return True
        except (OSError, ValueError, KeyError):
            return False

    def install(self, key, *, consent=False, progress=lambda message, fraction: None, cancel=None):
        if not consent:
            raise UserError("دانلود مدل به اجازهٔ تو نیاز دارد؛ از تنظیمات دانلود را شروع کن.")
        folder = self.path(key)
        folder.mkdir(parents=True, exist_ok=True)
        spec = self.catalog["models"][key]
        total = self.size(key)
        verified = set()
        required = 100 * 1024**2
        for f in spec["files"]:
            check_cancel(cancel)
            target = folder / f["name"]
            if (
                target.is_file()
                and target.stat().st_size == f["size"]
                and sha256(target, cancel) == f["sha256"]
            ):
                verified.add(f["name"])
                continue
            part = target.with_name(target.name + ".part")
            partial = part.stat().st_size if part.exists() else 0
            required += f["size"] - partial if partial <= f["size"] else f["size"]
        if shutil.disk_usage(folder).free < required:
            raise UserError("فضای خالی برای دانلود مدل کافی نیست. کمی فضا آزاد کن و دوباره تلاش کن.")
        completed = 0
        try:
            for f in spec["files"]:
                check_cancel(cancel)
                target = folder / f["name"]
                if f["name"] in verified:
                    completed += f["size"]
                    continue
                part = target.with_name(target.name + ".part")
                offset = part.stat().st_size if part.exists() else 0
                if offset > f["size"]:
                    part.unlink()
                    offset = 0
                if offset < f["size"]:
                    headers = {"Range": f"bytes={offset}-"} if offset else {}
                    with requests.get(f["url"], headers=headers, stream=True, timeout=(15, 45)) as response:
                        response.raise_for_status()
                        if offset and response.status_code == 206:
                            content_range = response.headers.get("Content-Range", "")
                            if not content_range.startswith(f"bytes {offset}-") or not content_range.endswith(
                                f"/{f['size']}"
                            ):
                                raise UserError("سرور ادامهٔ دانلود را درست پاسخ نداد؛ دوباره تلاش کن.")
                        else:
                            offset = 0
                        with part.open("ab" if offset else "wb") as output:
                            for block in response.iter_content(1024 * 256):
                                check_cancel(cancel)
                                if not block:
                                    continue
                                offset += len(block)
                                if offset > f["size"]:
                                    raise UserError("اندازهٔ فایل مدل با نسخهٔ تأییدشده مطابقت ندارد.")
                                output.write(block)
                                progress(
                                    f"دانلود {key} — {int((completed + offset) / 1024**2)} / {int(total / 1024**2)} MB",
                                    (completed + offset) / total,
                                )
                progress("بررسی سلامت فایل مدل…", completed / total)
                if part.stat().st_size != f["size"] or sha256(part, cancel) != f["sha256"]:
                    part.unlink(missing_ok=True)
                    raise UserError("فایل مدل سالم نبود. دوباره دانلود کن؛ فایل ناسالم استفاده نمی‌شود.")
                part.replace(target)
                completed += f["size"]
            marker = {
                "revision": spec["revision"],
                "files": {f["name"]: (folder / f["name"]).stat().st_mtime_ns for f in spec["files"]},
            }
            marker_part = folder / "verified.json.partial"
            marker_part.write_text(json.dumps(marker), encoding="utf8")
            marker_part.replace(folder / "verified.json")
            progress("مدل آماده است.", 1.0)
        except requests.RequestException as exc:
            raise UserError(
                "ارتباط دانلود قطع شد. دوباره بزن؛ بخش دریافت‌شده برای ادامه نگه داشته شده."
            ) from exc
        except OSError as exc:
            raise UserError("نوشتن مدل ممکن نشد؛ فضای دیسک و دسترسی پوشه را بررسی کن.") from exc
