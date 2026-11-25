import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from vocabcast.config import Paths
from vocabcast.domain import Candidate, CardContent
from vocabcast.lexicon import Lexicon
from vocabcast.pipeline import Pipeline
from vocabcast.storage import Store


@pytest.fixture(scope="session")
def lexicon():
    return Lexicon()


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "test.sqlite3")


@pytest.fixture
def pipeline(tmp_path, lexicon):
    pipeline = Pipeline(Paths(tmp_path / "data"))
    pipeline._lexicon = lexicon
    return pipeline


def seed_deck(store, title="A real example", item="evidence", key="evidence.n.01"):
    candidate = Candidate(
        item, key, "noun", "B2", "facts that help show what is true", "We need more evidence.", 12.0, 1
    )
    card = CardContent(
        item,
        "شواهد",
        candidate.definition,
        candidate.definition,
        "noun",
        "B2",
        candidate.sentence,
        "به شواهد بیشتری نیاز داریم.",
        "This is useful evidence.",
        "این شواهد مفید است.",
        title,
        12.0,
        1,
    )
    jid = store.new_job(title, {"kind": "transcript"})
    store.update_job(jid, stage="generate", confirmed="explicit confirmation")
    did = store.commit_deck(jid, [candidate], {candidate.key: card})
    return did, candidate, card
