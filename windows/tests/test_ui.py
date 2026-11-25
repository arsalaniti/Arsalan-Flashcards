from PySide6.QtCore import Qt

from vocabcast.domain import Candidate
from vocabcast.tablemodels import CandidateModel
from vocabcast.ui import MainWindow


def test_rtl_pages_and_empty_preview_do_not_generate(qtbot, pipeline):
    window = MainWindow(pipeline)
    qtbot.addWidget(window)
    window.show()
    assert window.layoutDirection() == Qt.RightToLeft
    assert not window.generate_button.isEnabled()
    for i in range(5):
        window.show_page(i)
        assert window.stack.currentIndex() == i


def test_candidate_selection_in_virtual_table():
    candidate = Candidate("evidence", "sense", "noun", "B2", "facts", "Evidence matters.", None, 1)
    model = CandidateModel([candidate])
    assert model.setData(model.index(0, 0), Qt.Unchecked, Qt.CheckStateRole)
    assert not candidate.selected
    assert model.setData(model.index(0, 0), Qt.Checked, Qt.CheckStateRole)
    assert candidate.selected


def test_actual_background_preview_keeps_event_loop_responsive(qtbot, pipeline):
    window = MainWindow(pipeline)
    qtbot.addWidget(window)
    window.show()
    window.import_demo()
    with qtbot.waitSignal(window.task.finished, timeout=60000):
        assert window.task.isRunning()
        # Navigation remains usable during actual vocabulary analysis.
        qtbot.mouseClick(window.nav_buttons[2], Qt.LeftButton)
        assert window.stack.currentIndex() == 2
    assert window.candidate_model.rowCount() > 0
    assert pipeline.store.decks() == []
    assert window.stack.currentIndex() == 1
    assert window.generate_button.isEnabled()


def test_starting_a_second_source_clears_the_previous_preview(qtbot, pipeline):
    from vocabcast.config import ASSETS

    old = pipeline.store.new_job("First source", {"kind": "transcript", "path": str(ASSETS / "demo.txt")})
    pipeline.prepare(old)
    window = MainWindow(pipeline)
    qtbot.addWidget(window)
    window.load_preview(old)
    assert window.candidate_model.rowCount() > 0
    window.create_job({"kind": "transcript", "path": str(ASSETS / "demo.txt")}, "Second source")
    assert window.candidate_model.rowCount() == 0
    with qtbot.waitSignal(window.task.finished, timeout=60000):
        pass
    assert pipeline.store.job(window.jid)["title"] == "Second source"
