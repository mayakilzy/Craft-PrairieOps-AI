"""UI smoke tests with Playwright (P00-T04).

Starts the real uvicorn server (API + built SPA) against a seeded temporary
database and visits every route at desktop and mobile widths. Requires
web/dist to exist: `cd web && npm run build` (scripts/verify_phase.py does
this). No network access is needed — everything runs on localhost.
"""

import socket
import threading
import time

import pytest
import uvicorn
from conftest import REPO_ROOT, run_migrations
from playwright.sync_api import sync_playwright

from api.app.config import Settings
from api.app.db import create_session_factory
from api.app.main import create_app
from api.app.modules.demo.seeding import seed_database
from api.app.paths import repo_root

web_dist = REPO_ROOT / "web" / "dist" / "index.html"
pytestmark = pytest.mark.skipif(
    not web_dist.is_file(),
    reason="web/dist not built — run `npm run build` in web/ (verify_phase.py does this)",
)

ROUTES = [
    ("/", "Craft PrairieOps AI"),
    ("/farm", "Farm portal"),
    ("/industrial", "Industrial portal"),
    ("/regional", "Regional portal"),
    ("/robotics", "IoT / Robotics lab"),
]
VIEWPORTS = [("desktop", 1280, 800), ("mobile", 375, 667)]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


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
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


def page_at(browser, server_url: str, path: str, width: int, height: int):
    context = browser.new_context(viewport={"width": width, "height": height})
    page = context.new_page()
    page.goto(server_url + path, wait_until="networkidle")
    return page, context


@pytest.mark.parametrize("route,heading", ROUTES)
@pytest.mark.parametrize("viewport", VIEWPORTS, ids=[v[0] for v in VIEWPORTS])
def test_route_renders(browser, server_url, route, heading, viewport):
    """P00-T04: coherent shell, demo badge, honest labels at both widths."""
    name, width, height = viewport
    page, context = page_at(browser, server_url, route, width, height)
    try:
        # Shell is coherent: brand, demo badge, all four nav links present.
        assert page.locator(".brand").inner_text().strip() != ""
        badge = page.locator(".badge-demo")
        assert badge.is_visible()
        assert "SYNTHETIC" in badge.inner_text()
        for item in ("Farm", "Industrial", "Regional", "Robotics Lab"):
            assert page.locator(".main-nav", has_text=item).first.is_visible()

        # The route shows its own heading.
        assert page.locator("h1", has_text=heading.split(" — ")[0]).first.is_visible()

        # No horizontal overflow at this viewport.
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert overflow <= 1, f"horizontal overflow of {overflow}px at {name}"

        # Unavailable features are honestly labeled, never presented as built.
        for empty in page.locator(".empty-state h2").all():
            text = empty.inner_text().lower()
            assert "not built yet" in text
    finally:
        context.close()


def test_farm_portal_lists_seeded_fields(browser, server_url):
    """The seeded records table reads real persisted data through the API."""
    page, context = page_at(browser, server_url, "/farm", 1280, 800)
    try:
        page.wait_for_selector("tbody tr")
        rows = page.locator("tbody tr")
        assert rows.count() == 3
        assert "North Demo Field" in page.locator("tbody").inner_text()
        assert page.locator(".badge-origin-synthetic").first.is_visible()
    finally:
        context.close()


def test_api_status_indicator_ready(browser, server_url):
    """Header status pill reflects a truthful ready state."""
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        page.wait_for_selector(".api-status.status-ok", timeout=10_000)
        assert "ready" in page.locator(".api-status").inner_text()
    finally:
        context.close()


def test_api_down_indicator(browser, server_url):
    """Route interception simulates API loss; the pill must say unreachable."""
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    context.route("**/api/**", lambda route: route.abort())
    page = context.new_page()
    page.goto(server_url + "/", wait_until="domcontentloaded")
    try:
        page.wait_for_selector(".api-status.status-down", timeout=10_000)
        assert "unreachable" in page.locator(".api-status").inner_text()
    finally:
        context.close()
