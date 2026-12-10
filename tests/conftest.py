import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from txt2sql.db import ReadOnlyDB, build_database

FIXTURE = Path(__file__).parent / "fixtures" / "mini_olist"


@pytest.fixture(scope="session")
def db_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "mini.duckdb"
    build_database(FIXTURE, path)
    return path


@pytest.fixture
def db(db_path):
    d = ReadOnlyDB(db_path)
    yield d
    d.close()


class FakeLLM:
    """Faux client Claude : renvoie des réponses écrites à l'avance et garde la trace des appels."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def complete(self, system, user, max_tokens, model):
        self.calls.append({"system": system, "user": user, "model": model})
        return self.answers.pop(0), {"input_tokens": 100, "output_tokens": 20}


@pytest.fixture
def fake_llm():
    return FakeLLM
