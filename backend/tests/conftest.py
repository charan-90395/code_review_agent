from pathlib import Path
from typing import Iterator

import pytest

from app.config import get_settings


@pytest.fixture(autouse=True)
def isolate_review_db(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Path]:
    """Ensure every test uses an isolated temporary SQLite DB instead of backend/data/reviews.db."""
    db_file = tmp_path / "reviews.db"
    monkeypatch.setenv("REVIEW_DB_PATH", str(db_file))
    get_settings.cache_clear()
    try:
        yield db_file
    finally:
        get_settings.cache_clear()


@pytest.fixture(autouse=True)
def disable_real_eslint_in_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep pytest independent of local Node/ESLint installations."""
    monkeypatch.setattr("app.tools.analyzers.eslint_analyzer.shutil.which", lambda _: None)
