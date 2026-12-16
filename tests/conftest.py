"""Test setup: runs the app against a throwaway SQLite database.

Run from the repository root:
    pip install -r requirements-dev.txt
    python -m pytest tests

To run against PostgreSQL instead, point TEST_DATABASE_URL at an empty
database you can wipe (never the live one): its tables are dropped.
"""
import os
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DB_FILE = os.path.join(tempfile.mkdtemp(prefix="portal-tests-"), "test.db")

# Must be set before the app module is imported.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_DB_FILE}"
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.pop("MAIL_PASSWORD", None)
os.environ.pop("STOCKTAKE_LEADER_PASSWORD", None)
os.environ.pop("PARTS_ADMIN_PASSWORD", None)

os.chdir(ROOT)
sys.path.insert(0, ROOT)

import app as portal  # noqa: E402


@pytest.fixture()
def app_module():
    return portal


@pytest.fixture()
def client():
    portal.app.config["TESTING"] = True
    portal.app.config["MAIL_PASSWORD"] = ""
    portal.mail.state.suppress = True
    with portal.app.app_context():
        portal.db.session.remove()
        portal.db.drop_all()
        portal.db.create_all()
    with portal.app.test_client() as c:
        yield c
    with portal.app.app_context():
        portal.db.session.remove()


@pytest.fixture()
def first_part():
    """A normal (non-reagent, non-consumable) part from the real catalogue."""
    return next(p for p in portal.parts_db if not portal.is_reagent(p) and not portal.is_consumable(p))


@pytest.fixture()
def first_reagent():
    return next(p for p in portal.parts_db if portal.is_reagent(p))


def xhr_get(client, url):
    return client.get(url, headers={"X-Requested-With": "XMLHttpRequest"})
