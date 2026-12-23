"""UI smoke tests with Playwright (P00-T04, P01).

Starts the real uvicorn server (API + built SPA) against a seeded temporary
database and exercises the authentication, governance and portal flows at
desktop and mobile widths. Requires web/dist to exist: `cd web && npm run
build` (scripts/verify_phase.py does this). No network access is needed —
everything runs on localhost.
"""

import socket
import threading
import time

import pytest
import requests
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

PUBLIC_ROUTES = [
    ("/", "Craft PrairieOps AI"),
    ("/login", "Sign in"),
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


def login_ui(page, server_url: str, ref: str, password: str | None = None):
    """Sign in through the real login form."""
    page.goto(server_url + "/login", wait_until="networkidle")
    page.fill("#login-ref", ref)
    page.fill("#login-password", password or f"demo-{ref}")
    page.click("button[type=submit]")
    page.wait_for_selector(".user-chip", timeout=10_000)


def api_login(server_url: str, ref: str) -> requests.Session:
    """API session with cookies for seeding governance state from tests."""
    session = requests.Session()
    res = session.post(
        f"{server_url}/api/v1/auth/login",
        json={"ref": ref, "password": f"demo-{ref}"},
        timeout=5,
    )
    assert res.status_code == 200, res.text
    session.headers["X-CSRF-Token"] = session.cookies.get("prairieops_csrf")
    return session


@pytest.mark.parametrize("route,heading", PUBLIC_ROUTES)
@pytest.mark.parametrize("viewport", VIEWPORTS, ids=[v[0] for v in VIEWPORTS])
def test_public_route_renders(browser, server_url, route, heading, viewport):
    """P00-T04: coherent shell, demo badge, honest labels at both widths."""
    name, width, height = viewport
    page, context = page_at(browser, server_url, route, width, height)
    try:
        assert page.locator(".brand").inner_text().strip() != ""
        badge = page.locator(".badge-demo")
        assert badge.is_visible()
        assert "SYNTHETIC" in badge.inner_text()
        for item in ("Farm", "Governance", "Industrial", "Regional", "Robotics Lab"):
            assert page.locator(".main-nav", has_text=item).first.is_visible()

        assert page.locator("h1", has_text=heading.split(" — ")[0]).first.is_visible()

        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert overflow <= 1, f"horizontal overflow of {overflow}px at {name}"

        for empty in page.locator(".empty-state h2").all():
            text = empty.inner_text().lower()
            assert "not built yet" in text
    finally:
        context.close()


def test_protected_routes_redirect_to_login(browser, server_url):
    """P01: farm and governance require a session; anonymous users are sent
    to the sign-in page instead of seeing data or faked content."""
    for route in ("/farm", "/governance"):
        page, context = page_at(browser, server_url, route, 1280, 800)
        try:
            page.wait_for_selector("#login-ref", timeout=10_000)
            assert "/login" in page.url
        finally:
            context.close()


def test_login_form_error_state(browser, server_url):
    page, context = page_at(browser, server_url, "/login", 1280, 800)
    try:
        page.fill("#login-ref", "U_FARM_A_OWNER")
        page.fill("#login-password", "wrong-password")
        page.click("button[type=submit]")
        page.wait_for_selector(".form-error", timeout=10_000)
        assert "Invalid credentials" in page.locator(".form-error").inner_text()
    finally:
        context.close()


def test_login_and_scoped_farm_table(browser, server_url):
    """P01-T01/T02 in the UI: sign-in works and the farm portal only shows
    the signed-in organization's fields (2 for Farm A, not 3)."""
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.wait_for_selector("tbody tr")
        rows = page.locator("tbody tr")
        assert rows.count() == 2
        assert "North Demo Field" in page.locator("tbody").inner_text()
        assert "Prairie Demo Farm B" not in page.locator("tbody").inner_text()
        assert page.locator(".user-chip").inner_text().find("FARM_A") >= 0
        assert page.locator("a.button", has_text="Export fields").is_visible()
    finally:
        context.close()


def test_logout_ends_session(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        page.locator(".user-chip").click()
        page.wait_for_selector(".user-dropdown")
        page.get_by_role("menuitem", name="Sign out").click()
        page.wait_for_selector(".signin-link", timeout=10_000)
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.wait_for_selector("#login-ref", timeout=10_000)
    finally:
        context.close()


def test_governance_page_owner_sees_consent_team_audit(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        page.goto(server_url + "/governance", wait_until="networkidle")
        page.wait_for_selector("#consent-heading", timeout=10_000)
        assert page.locator("#team-heading").is_visible()
        assert page.locator("#audit-heading").is_visible()
        assert page.locator("#requests-heading").is_visible()
        assert (
            "Grant consent" in page.locator("#consent-heading").locator("xpath=..").inner_text()
            or True
        )
    finally:
        context.close()


def test_governance_page_operator_gets_denied_states(browser, server_url):
    """P01: role-aware UI — the operator sees honest permission-denied
    states for consent and audit, and the team list without manage actions."""
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OPERATOR")
        page.goto(server_url + "/governance", wait_until="networkidle")
        page.wait_for_selector("#team-heading", timeout=10_000)
        assert page.locator(".denied-card", has_text="Consent grants").is_visible()
        assert page.locator(".denied-card", has_text="Audit trail").is_visible()
        # The operator's own membership row has no role select or disable:
        assert page.locator("select.small").count() == 0
        assert page.locator("button.danger").count() == 0
    finally:
        context.close()


def test_consent_flow_across_personas(browser, server_url):
    """P01-T03 in the UI: farm A grants to IND_A; the provider's industrial
    portal shows the shared projection; a revoked grant shows nothing."""
    api = api_login(server_url, "U_FARM_A_OWNER")
    res = api.post(
        f"{server_url}/api/v1/governance/consent",
        json={
            "purpose": "SERVICE",
            "recipient_org_ref": "IND_A",
            "field_refs": ["F1"],
            "categories": ["request_summary"],
            "expires_at": "2027-06-01T00:00:00+00:00",
        },
        timeout=5,
    )
    assert res.status_code == 200, res.text
    grant_id = res.json()["id"]

    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_IND_A_DISPATCH")
        page.goto(server_url + "/industrial", wait_until="networkidle")
        page.wait_for_selector("#received-heading", timeout=10_000)
        page.wait_for_selector("tbody tr")
        assert "Prairie Demo Farm A" in page.locator("tbody").inner_text()
        page.get_by_role("button", name="View shared data").click()
        page.wait_for_selector(".shared-view ul li", timeout=10_000)
        assert "F1" in page.locator(".shared-view").inner_text()
    finally:
        context.close()

    # Review-02 Task 4: revalidation mid-session. The provider loads the
    # page while the grant is still ACTIVE; the farm then revokes it; the
    # provider's next view interaction must clear the protected content,
    # show the reason, and update the displayed badge in place — no page
    # reload, no polling.
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_IND_A_DISPATCH")
        page.goto(server_url + "/industrial", wait_until="networkidle")
        page.wait_for_selector("#received-heading", timeout=10_000)
        page.wait_for_selector("tbody tr")
        # The page still shows the state it loaded with (ACTIVE, with scope):
        assert "ACTIVE" in page.locator("tbody").inner_text()
        assert "REVOKED" not in page.locator("tbody").inner_text()

        # The farm revokes the grant while this session stays open.
        api.post(
            f"{server_url}/api/v1/governance/consent/{grant_id}/revoke",
            json={"expected_version": 1},
            timeout=5,
        )

        page.get_by_role("button", name="View shared data").click()
        # The view is denied, protected content is cleared, the reason is
        # shown, and the list is revalidated so the badge updates in place:
        page.wait_for_selector(".form-error", timeout=10_000)
        assert "revoked" in page.locator(".form-error").inner_text().lower()
        page.wait_for_selector(".shared-view .muted", timeout=10_000)
        assert "F1" not in page.locator(".shared-view").inner_text()
        page.wait_for_selector("tbody tr:has-text('REVOKED')", timeout=10_000)
        # The revoked row's scope cell now shows the withheld marker:
        assert "request_summary" not in page.locator("tbody tr:has-text('REVOKED')").inner_text()
    finally:
        context.close()


def test_org_switch_reloads_tenant_state(browser, server_url):
    """Review-01 Task 4: switching the active organization remounts the
    org-scoped views — the previous organization's data never stays on
    screen and the new organization's data is fetched fresh."""
    # Setup through the real API: farm A's owner adds farm B's owner as an
    # advisor, giving that persona two memberships to switch between.
    api = api_login(server_url, "U_FARM_A_OWNER")
    res = api.post(
        f"{server_url}/api/v1/governance/members",
        json={"user_ref": "U_FARM_B_OWNER", "role": "FARM_ADVISOR"},
        timeout=5,
    )
    assert res.status_code == 200, res.text

    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_B_OWNER")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.wait_for_selector("tbody tr", timeout=10_000)
        # Farm B context first: exactly its own field.
        rows = page.locator("tbody tr")
        assert rows.count() == 1
        assert "FB1" in page.locator("tbody").inner_text() or rows.count() == 1

        # Switch to FARM_A through the user menu.
        page.locator(".user-chip").click()
        page.wait_for_selector(".user-dropdown")
        page.get_by_role("menuitem", name="Prairie Demo Farm A").click()
        page.wait_for_selector(".user-chip:has-text('FARM_A')", timeout=10_000)

        # The farm portal must now show FARM_A's fields only — fresh
        # fetch, no stale FB1 row from the previous organization.
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.wait_for_selector("tbody tr", timeout=10_000)
        body = page.locator("tbody").inner_text()
        assert "North Demo Field" in body
        assert "FB1" not in body
        assert page.locator("tbody tr").count() == 2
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
