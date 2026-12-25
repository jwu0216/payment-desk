"""Shared by every test file."""

import pytest
from empty_database import connect_to_empty_test_database


@pytest.fixture
def engine():
    """An empty test database for every test."""
    engine = connect_to_empty_test_database()
    yield engine
    engine.dispose()
