import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    """Rate limits are counted in the cache, which outlives a test. Without this,
    enough REST tests within a minute start answering each other with 429."""
    cache.clear()
