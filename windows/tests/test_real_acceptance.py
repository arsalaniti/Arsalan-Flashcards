import os
from pathlib import Path

import pytest

from vocabcast.selftest import run


@pytest.mark.integration
@pytest.mark.skipif(
    not os.environ.get("VOCABCAST_TEST_MODELS"),
    reason="Set VOCABCAST_TEST_MODELS to explicitly provisioned real models",
)
def test_real_audio_translation_ui_and_persistence(tmp_path):
    assert run(tmp_path / "real-model-acceptance.json", Path(os.environ["VOCABCAST_TEST_MODELS"])) == 0
