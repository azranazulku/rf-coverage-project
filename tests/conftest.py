import pytest


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    """Every test gets its own empty database and a known control PIN."""
    monkeypatch.setenv("RF_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("RF_CONTROL_TOKEN", "test-pin")
    import db
    db.init_db()
    yield


@pytest.fixture
def client():
    from app import create_app
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()
