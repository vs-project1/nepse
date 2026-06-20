from backend.degradation import (
    add_warning,
    ensure_warning_fields,
    PROVIDER_DETAILS_FAILED,
    MARKET_STATUS_UNKNOWN,
)


def test_ensure_warning_fields_sets_defaults():
    meta = {"source": "live"}
    ensure_warning_fields(meta)
    assert meta["warnings"] == []
    assert meta["degraded"] is False


def test_ensure_warning_fields_preserves_existing():
    meta = {"warnings": [{"code": "X", "message": "m", "detail": {}}], "degraded": True}
    ensure_warning_fields(meta)
    assert len(meta["warnings"]) == 1
    assert meta["degraded"] is True


def test_add_warning_appends_and_flags():
    meta = {}
    ensure_warning_fields(meta)
    add_warning(meta, PROVIDER_DETAILS_FAILED, "details failed", {"symbol": "NABIL"})
    assert meta["degraded"] is True
    assert meta["warnings"][0] == {
        "code": PROVIDER_DETAILS_FAILED,
        "message": "details failed",
        "detail": {"symbol": "NABIL"},
    }


def test_add_warning_defaults_detail_to_empty_dict():
    meta = {}
    add_warning(meta, MARKET_STATUS_UNKNOWN, "no market flag")
    assert meta["warnings"][0]["detail"] == {}
