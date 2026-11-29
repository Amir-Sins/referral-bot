"""Shared test configuration: isolated database and a fake bot token."""
from __future__ import annotations

import os
import tempfile

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(prefix="refapp-test-"), "test.db")
os.environ["BOT_TOKEN"] = "123456:TEST-TOKEN"
os.environ["RUN_BOT"] = "0"
os.environ.pop("TURSO_DATABASE_URL", None)
os.environ.pop("TURSO_AUTH_TOKEN", None)
os.environ["ADMIN_IDS"] = "424242"
os.environ["BOT_USERNAME"] = "test_bot"
os.environ.pop("CHANNEL_ID", None)
os.environ.pop("CHANNEL_INVITE_LINK", None)

import pytest
from fastapi.testclient import TestClient

from app.web.server import create_app


@pytest.fixture(scope="session")
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    """A private database per test so tests never see each other's rows."""
    from app import database

    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    return database
