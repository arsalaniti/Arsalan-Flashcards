from __future__ import annotations

import hashlib

from PySide6.QtCore import Qt

from .localization import tr
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


class CandidateEditor(QDialog):
    def __init__(self, candidate, lexicon, parent=None):
        super().__init__(parent)
        self.candidate = candidate
        self.lexicon = lexicon
        self.setWindowTitle(tr("بازبینی — {word}", word=candidate.item))
        self.resize(760, 760)
        layout = QVBoxLayout(self)
        heading = QLabel(candidate.item)
        heading.setObjectName("hero")
        heading.setLayoutDirection(Qt.LeftToRight)
        layout.addWidget(heading)
        notice = QLabel(
            tr("معنی و سطحِ پیشنهادی قطعی نیستند. فیلدهای فارسیِ خالی با مدل محلی تکمیل می‌شوند. جملهٔ منبع تغییر نمی‌کند.")
        )
        notice.setWordWrap(True)
        notice.setObjectName("notice")
        layout.addWidget(notice)
        if candidate.warnings:
            warning = QLabel("\n".join(tr(value) for value in candidate.warnings))
            warning.setWordWrap(True)
            layout.addWidget(warning)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)
        body = QWidget()
        form = QFormLayout(body)
        scroll.setWidget(body)
        sentence = QPlainTextEdit(candidate.sentence)
        sentence.setReadOnly(True)
        sentence.setMaximumHeight(95)
        sentence.setLayoutDirection(Qt.LeftToRight)
        form.addRow(tr("جملهٔ واقعی منبع"), sentence)
        contexts = candidate.extra.get("contexts", [])
        if len(contexts) > 1:
            from .domain import timestamp

            examples = QPlainTextEdit(
                "\n\n".join(f"{timestamp(c.get('start'))} · {c['sentence']}" for c in contexts)
            )
            examples.setReadOnly(True)
            examples.setMaximumHeight(120)
            examples.setLayoutDirection(Qt.LeftToRight)
            form.addRow(tr("کاربردهای دیگر همین نامزد"), examples)
        self.level = QComboBox()
        self.level.addItem(tr("برآورد خودکار لغت‌نامه"), "auto")
        self.level.addItem(tr("Unknown / طبقه‌بندی‌نشده"), None)
        for level in ("A1", "A2", "B1", "B2", "C1", "C2"):
            self.level.addItem(level, level)
        self.level.setCurrentIndex(max(0, self.level.findData(candidate.extra.get("level_override", "auto"))))
        form.addRow(tr("اصلاح دستی سطح CEFR"), self.level)
        self.senses = QComboBox()
        self.senses.setLayoutDirection(Qt.LeftToRight)
        self.senses.addItem(tr("Keep proposed meaning / معنای پیشنهادی"), None)
        for sid in candidate.extra.get("sense_options", []):
            sense = lexicon.senses(candidate.item)
            selected = next((s for s in sense if s.name() == sid), None)
            if selected:
                self.senses.addItem(
                    f"{sid} — {selected.definition()}", (sid, selected.definition(), selected.pos())
                )
        form.addRow(tr("انتخاب معنی لغت‌نامه"), self.senses)
        self.fields = {}
        editorial = lexicon.editorial_for(candidate)
        manual = candidate.extra.get("manual", {})
        example = (
            manual.get("simple_example")
            or editorial.get("example")
            or candidate.extra.get("dictionary_example", "")
        )
        specs = [
            ("definition", "تعریف سادهٔ انگلیسی", candidate.definition, False),
            ("contextual_meaning", "معنی در بافت", "", bool(candidate.extra.get("batch_preview"))),
            ("persian", "معنی طبیعی فارسی", editorial.get("persian", "") or candidate.extra.get("preview_persian", ""), True),
            ("source_translation", "ترجمهٔ فارسی جملهٔ منبع", "", True),
            ("simple_example", "مثال سادهٔ دیگر", example, False),
            (
                "example_translation",
                "ترجمهٔ فارسی مثال",
                editorial.get("example_fa", "") if example == editorial.get("example") else "",
                True,
            ),
            ("literal_english", "توضیح لفظی انگلیسی، در صورت کاربرد", editorial.get("literal_en", ""), False),
            ("literal_persian", "معنی لفظی فارسی، در صورت کاربرد", editorial.get("literal_fa", ""), True),
        ]
        for key, label, default, rtl in specs:
            edit = QPlainTextEdit(manual.get(key, default))
            edit.setMaximumHeight(72)
            edit.setLayoutDirection(Qt.RightToLeft if rtl else Qt.LeftToRight)
            self.fields[key] = edit
            form.addRow(tr(label), edit)
        self.fields["simple_example"].textChanged.connect(self.fields["example_translation"].clear)
        self.fields["definition"].textChanged.connect(self.definition_changed)
        note = QLabel(
            tr("با تغییر مثال انگلیسی، ترجمهٔ قبلی آن پاک می‌شود؛ تغییر تعریف هم معنی فارسی قبلی را پاک می‌کند.")
        )
        note.setWordWrap(True)
        form.addRow(note)
        self.senses.currentIndexChanged.connect(self.sense_changed)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText(tr("ذخیرهٔ اصلاح‌ها"))
        buttons.button(QDialogButtonBox.Cancel).setText(tr("انصراف"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def definition_changed(self):
        for key in ("persian", "contextual_meaning", "literal_english", "literal_persian"):
            self.fields[key].clear()

    def sense_changed(self):
        value = self.senses.currentData()
        if value:
            self.fields["definition"].setPlainText(value[1])
            sense = next((s for s in self.lexicon.senses(self.candidate.item) if s.name() == value[0]), None)
            self.fields["simple_example"].setPlainText(self.lexicon.example_for(sense, self.candidate.item))
            self.fields["persian"].clear()
            self.fields["example_translation"].clear()

    def apply(self):
        from .lexicon import POS_NAMES

        value = self.senses.currentData()
        if value:
            self.candidate.sense_id = value[0]
            self.candidate.pos = POS_NAMES.get(value[2], self.candidate.pos)
            self.candidate.ambiguous = False
            self.candidate.extra["curated"] = False
            sense = next((s for s in self.lexicon.senses(self.candidate.item) if s.name() == value[0]), None)
            self.candidate.extra["dictionary_example"] = self.lexicon.example_for(sense, self.candidate.item)
            self.candidate.level, self.candidate.classification = self.lexicon.classify(
                self.candidate.item, self.candidate.pos
            )
        manual = {
            key: field.toPlainText().strip()
            for key, field in self.fields.items()
            if field.toPlainText().strip()
        }
        if not value and manual.get("definition") and manual["definition"] != self.candidate.definition:
            meaning = " ".join(manual["definition"].casefold().split())
            self.candidate.sense_id = "manual:" + hashlib.sha256(meaning.encode()).hexdigest()[:20]
            self.candidate.ambiguous = False
            self.candidate.extra["curated"] = False
        self.candidate.extra["manual"] = manual
        self.candidate.definition = manual.get("definition", self.candidate.definition)
        level = self.level.currentData()
        if level != "auto":
            self.candidate.extra["level_override"] = level
            self.candidate.level = level
            self.candidate.classification = "برآورد دستی کاربر؛ سطح تأییدشدهٔ لغت‌نامه نیست"
        else:
            self.candidate.extra.pop("level_override", None)
            self.candidate.level, self.candidate.classification = self.lexicon.classify(
                self.candidate.item, self.candidate.pos
            )


class CardEditor(QDialog):
    def __init__(self, content, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("ویرایش اطلاعات کارت"))
        self.resize(720, 760)
        self.content = dict(content)
        layout = QVBoxLayout(self)
        info = QLabel(tr("اصلاح معنی‌ها روی همین منبع اعمال می‌شود و زمان‌بندی مرور حفظ می‌شود."))
        info.setWordWrap(True)
        layout.addWidget(info)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)
        widget = QWidget()
        form = QFormLayout(widget)
        scroll.setWidget(widget)
        self.fields = {}
        for key, label, direction in [
            ("persian", "معنی فارسی", Qt.RightToLeft),
            ("definition", "تعریف انگلیسی", Qt.LeftToRight),
            ("contextual_meaning", "معنی در بافت", Qt.LeftToRight),
            ("source_translation", "ترجمهٔ جملهٔ منبع", Qt.RightToLeft),
            ("simple_example", "مثال دیگر", Qt.LeftToRight),
            ("example_translation", "ترجمهٔ مثال", Qt.RightToLeft),
            ("literal_persian", "معنی لفظی فارسی", Qt.RightToLeft),
            ("literal_english", "توضیح لفظی انگلیسی", Qt.LeftToRight),
        ]:
            field = QPlainTextEdit(content.get(key, ""))
            field.setMaximumHeight(90)
            field.setLayoutDirection(Qt.RightToLeft if key == "contextual_meaning" and content.get("answer_status") else direction)
            form.addRow(tr(label), field)
            self.fields[key] = field
        self.fields["simple_example"].textChanged.connect(self.fields["example_translation"].clear)
        self.fields["definition"].textChanged.connect(self.definition_changed)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText(tr("ذخیره"))
        buttons.button(QDialogButtonBox.Cancel).setText(tr("انصراف"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def definition_changed(self):
        for key in ("persian", "contextual_meaning", "literal_english", "literal_persian"):
            self.fields[key].clear()

    def values(self):
        result = dict(self.content)
        result.update({k: v.toPlainText().strip() for k, v in self.fields.items()})
        return result
