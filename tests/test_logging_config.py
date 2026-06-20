import logging
import os
from pathlib import Path
import importlib


def _reset_logging_module():
    import backend.logging_config as lc
    importlib.reload(lc)
    return lc


def test_configure_logging_is_idempotent(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    lc = _reset_logging_module()
    lc.configure_logging()
    count_after_first = len(logging.getLogger().handlers)
    lc.configure_logging()
    count_after_second = len(logging.getLogger().handlers)
    assert count_after_first == count_after_second
    assert count_after_first >= 2  # console + file


def test_configure_logging_respects_env_level(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    lc = _reset_logging_module()
    lc.configure_logging()
    assert logging.getLogger().level == logging.DEBUG


def test_configure_logging_creates_log_file(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    lc = _reset_logging_module()
    lc.configure_logging()
    logging.getLogger("test").warning("hello")
    for h in logging.getLogger().handlers:
        h.flush()
    assert (Path(tmp_path) / "logs" / "app.log").exists()
