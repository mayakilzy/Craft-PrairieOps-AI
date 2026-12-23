"""Shared Playwright fixtures for the UI suite.

Starts the real uvicorn server (API + built SPA) against a seeded temporary
database and provides a Chromium browser instance. web/dist must exist:
`cd web && npm run build` (scripts/verify_phase.py does this). Everything
runs on localhost — no network access.
"""

import importlib.util
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import sync_playwright

from api.app.config import Settings
from api.app.db import create_session_factory
from api.app.main import create_app
from api.app.modules.demo.seeding import seed_database
from api.app.paths import repo_root

# The parent tests/conftest.py is shadowed by this file for imports from
# inside tests/ui, so load it by path and re-export its helpers.
_parent_path = Path(__file__).resolve().parents[1] / "conftest.py"
_spec = importlib.util.spec_from_file_location("tests_parent_conftest", _parent_path)
_parent = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_parent)
REPO_ROOT = _parent.REPO_ROOT
run_migrations = _parent.run_migrations

web_dist = REPO_ROOT / "web" / "dist" / "index.html"

pytestmark = pytest.mark.skipif(
    not web_dist.is_file(),
    reason="web/dist not built — run `npm run build` in web/ (verify_phase.py does this)",
)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def seed_module_db(tmp_path_factory):
    """Module-scoped migrated + seeded database URL."""
    url = f"sqlite:///{tmp_path_factory.mktemp('ui') / 'ui.db'}"
    run_migrations(url)
    factory = create_session_factory(database_url=url)
    with factory() as session:
        seed_database(session, repo_root())
        session.commit()
    return url


@pytest.fixture(scope="module")
def server_url(seed_module_db):
    """Run the real uvicorn server (API + built SPA) in a background thread."""
    app = create_app(Settings(database_url=seed_module_db))
    port = free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()
