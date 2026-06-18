from unittest.mock import MagicMock
import pytest
from sqlalchemy.orm import Session

@pytest.fixture
def mock_db() -> MagicMock:
    """Fixture providing a mock SQLAlchemy Session."""
    return MagicMock(spec=Session)

@pytest.fixture
def mock_redis(monkeypatch) -> MagicMock:
    """Fixture providing a mock Redis client."""
    client = MagicMock()
    # Mock redis keys and get/set
    client.keys.return_value = []
    client.get.return_value = None
    client.set.return_value = True
    
    # Patch get_redis_client to return the mock
    monkeypatch.setattr("src.database.redis.get_redis_client", lambda: client)
    return client
