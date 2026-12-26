import os
import sys
from pathlib import Path

import pytest

API_DIR = Path(__file__).resolve().parent.parent
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        env_file = API_DIR / ".env"
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                if line.startswith("DATABASE_URL="):
                    url = line.split("=", 1)[1].strip()
                    break
    assert url, "DATABASE_URL is not configured (copy .env.example to .env)"
    return url


# Point the app at the test database + a temporary upload folder *before* importing it.
os.environ["DATABASE_URL"] = _database_url().rsplit("/", 1)[0] + "/dokandar_test"
os.environ["UPLOADS_DIR"] = str(Path(os.environ.get("TEMP", str(API_DIR))) / "dokandar_test_uploads")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.deps import get_merchant_id  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Merchant  # noqa: E402

NEW_TABLES = "login_failures, password_links, user_sessions, shop_members, users"


@pytest.fixture(scope="session", autouse=True)
def _schema():
    # Rebuild the test schema from the models so it always matches the latest migration.
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if db.get(Merchant, 1) is None:
            db.add(Merchant(id=1, name="FreshBazaar", slug="freshbazaar"))
            db.commit()
    with engine.begin() as conn:
        conn.execute(
            text(
                "SELECT setval(pg_get_serial_sequence('merchants','id'), "
                "GREATEST((SELECT COALESCE(MAX(id),1) FROM merchants), 1))"
            )
        )
    yield
    with engine.begin() as conn:
        conn.execute(
            text("TRUNCATE TABLE order_items, orders, products, categories RESTART IDENTITY CASCADE")
        )
        conn.execute(text(f"TRUNCATE TABLE {NEW_TABLES} RESTART IDENTITY CASCADE"))
        conn.execute(text("DELETE FROM merchants"))
    engine.dispose()


@pytest.fixture(autouse=True)
def _clean_products():
    with engine.begin() as conn:
        conn.execute(
            text("TRUNCATE TABLE order_items, orders, products, categories RESTART IDENTITY CASCADE")
        )
        conn.execute(text(f"TRUNCATE TABLE {NEW_TABLES} RESTART IDENTITY CASCADE"))
        conn.execute(text("DELETE FROM merchants WHERE id <> 1"))
    yield


@pytest.fixture()
def client():
    app.dependency_overrides[get_merchant_id] = lambda: 1
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_merchant_id, None)


@pytest.fixture()
def anon_client():
    with TestClient(app) as c:
        yield c
