# tests/conftest.py
from datetime import datetime

import pytest

from assistant.core.rules import build_default_engine


@pytest.fixture(scope="session")
def now() -> datetime:
    """A fixed 'now' (Thursday 3:30 PM) so time-parsing tests never depend on the real clock."""
    return datetime(2026, 10, 29, 15, 30)


@pytest.fixture(scope="session")
def rules():
    return build_default_engine()
