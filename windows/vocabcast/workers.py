from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QThread, Signal

from .domain import Cancelled, UserError


class Task(QThread):
    progress = Signal(str, float)
    result = Signal(object)
    failure = Signal(str)

    def __init__(self, function, parent=None):
        super().__init__(parent)
        self.function = function
        self.cancel_event = threading.Event()

    def run(self):
        try:
            value = self.function(progress=self.progress.emit, cancel=self.cancel_event)
            self.result.emit(value)
        except (UserError, Cancelled) as exc:
            self.failure.emit(str(exc))
        except Exception:
            logging.exception("Background operation failed")
            self.failure.emit("پردازش با خطای فنی متوقف شد. دوباره تلاش کن؛ مرحله‌های ذخیره‌شده محفوظ‌اند.")
