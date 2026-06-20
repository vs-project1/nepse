import os
import socket
import threading
import time
import pytest
import uvicorn
import backend.db
from backend.main import app

@pytest.fixture(autouse=True)
def use_test_db(monkeypatch):
    """
    Automatically redirect all database operations to 'test_cache.db'
    during tests to avoid mutating or wiping the production/live cache.db.
    """
    db_file = "test_cache.db"
    monkeypatch.setattr(backend.db, "DB_FILE", db_file)
    
    # Initialize the test database
    backend.db.init_db()
    
    yield
    
    # Cleanup after test finishes
    try:
        with backend.db.get_conn() as conn:
            conn.execute("DELETE FROM stock_cache")
            conn.commit()
    except Exception:
        pass
        
    # Attempt to remove the database file
    if os.path.exists(db_file):
        try:
            os.remove(db_file)
        except Exception:
            pass

@pytest.fixture(scope="session")
def server_url():
    """
    Session-scoped fixture to start and stop uvicorn in a daemon thread.
    Returns the server URL.
    """
    # Find a free port
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()

    # Ensure uvicorn uses test_cache.db inside its thread
    backend.db.DB_FILE = "test_cache.db"

    # Configure and start uvicorn
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    # Wait for uvicorn to start serving requests
    host = "127.0.0.1"
    start_time = time.time()
    server_ready = False
    while time.time() - start_time < 5.0:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                server_ready = True
                break
        except (socket.error, ConnectionRefusedError):
            time.sleep(0.1)

    if not server_ready:
        raise RuntimeError("Failed to start uvicorn daemon server.")

    url = f"http://127.0.0.1:{port}"
    yield url

    # Graceful shutdown of uvicorn server
    server.should_exit = True
    thread.join(timeout=5.0)
