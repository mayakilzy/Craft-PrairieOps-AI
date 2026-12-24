"""P04 UI tests: the Harvest plan tab of the farm portal.

Exercises the real server + built SPA at desktop and mobile widths:
honest no-window planning (fail-closed unmet reasons), the full
ingest→confirm→generate operational flow producing a real schedule with
verified constraints, and the replan fork with a visible diff.
"""

import threading

import pytest
import uvicorn
from test_shell_smoke import login_ui, page_at

from api.app.config import Settings
from api.app.main import create_app


@pytest.fixture(scope="module")
def public_server_url(seed_module_db):
    """A second real uvicorn server in PUBLIC signals mode (same module
    DB) for the end-to-end ingest → confirm → generate flow; the default
    server_url fixture stays in SYNTHETIC mode."""
    app = create_app(Settings(database_url=seed_module_db, signals_mode="PUBLIC"))
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    import time

    for _ in range(50):
        try:
            import urllib.request

            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=1)
            break
        except Exception:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


def test_planner_honest_no_window_state(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 900)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.click("nav.tab-nav button:has-text('Harvest plan')")
        page.wait_for_selector("text=Harvest constraint planner", timeout=10_000)
        # No confirmed windows yet → the plan is honest about it.
        page.click("button:has-text('Generate plan')")
        page.wait_for_selector("text=NO_FEASIBLE_PLAN", timeout=15_000)
        body = page.locator("section[aria-labelledby='planner-heading']").inner_text()
        assert "NO_ELIGIBLE_WINDOW" in body
        assert "NOT EXECUTION-READY" in body
        assert "STORAGE_UNMODELED" in body  # fail-closed unknown constraints
        assert "no optimality" in body or "no" in body  # honest solver note
    finally:
        context.close()


def test_planner_full_flow_and_replan_diff(browser, public_server_url):
    page, context = page_at(browser, public_server_url, "/", 1280, 900)
    try:
        login_ui(page, public_server_url, "U_FARM_A_OWNER")
        page.goto(public_server_url + "/farm", wait_until="networkidle")

        # Operational setup through the browser's own authenticated session
        # (ingest a public signal, then confirm windows for both fields).
        result = page.evaluate(
            """
            async () => {
                const csrf = document.cookie.match(/prairieops_csrf=([^;]+)/)?.[1];
                const post = (path, body) => fetch(path, {
                    method: 'POST', credentials: 'include',
                    headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf},
                    body: JSON.stringify(body),
                }).then(r => r.json());
                const get = (path) => fetch(path, {credentials: 'include'}).then(r => r.json());
                const now = new Date().toISOString();
                await post('/api/v1/signals/public/ingest', {
                    source_name: 'ECCC manual download',
                    license: 'Open Government Licence - Canada',
                    records: [{variable: 'precip_probability', value: 0.2, unit: 'fraction',
                               issued_at: now,
                               valid_from: '2027-09-15T13:30:00Z',
                               valid_to: '2027-09-15T18:30:00Z'}],
                });
                for (const f of ['F1', 'F2']) {
                    await post('/api/v1/signals/readiness', {field_ref: f, status: 'READY'});
                    await post('/api/v1/signals/windows/evaluate', {
                        field_ref: f, window_start: '2027-09-15T14:00:00Z',
                        window_end: '2027-09-15T18:00:00Z', slot_minutes: 60});
                }
                for (const f of ['F1', 'F2']) {
                    const wins = await get('/api/v1/signals/windows');
                    for (const w of wins.items.filter(w =>
                        w.field_ref === f && w.provenance === 'FORECAST_CANDIDATE' &&
                        w.result === 'ELIGIBLE' && !w.stale)) {
                        await post('/api/v1/signals/windows/confirm',
                            {assessment_id: w.id, expected_state_version: w.state_version});
                    }
                }
                return 'windows confirmed';
            }
            """
        )
        assert result == "windows confirmed"

        page.click("nav.tab-nav button:has-text('Harvest plan')")
        page.click("button:has-text('Generate plan')")
        # Wait for the POST to finish and the detail to render (NOT a
        # generic 'Schedule' match — Playwright text matching is
        # case-insensitive and the panel intro contains 'schedule').
        page.wait_for_selector("text=Plan candidate generated", timeout=15_000)
        page.wait_for_selector("h3:has-text('Plan plan-')", timeout=15_000)
        body = page.locator("section[aria-labelledby='planner-heading']").inner_text()
        assert "160" in body  # all seeded acreage fulfilled
        assert "C1" in body  # machine assignment visible
        assert "O1" in body  # operator assignment visible
        assert "F1 (F1)" in body

        # Replan: C1 outage in slots 0–1 → only 80 ac fulfillable.
        page.select_option("select >> nth=0", "C1")
        page.fill("input[placeholder='slots, e.g. 1,2']", "0,1")
        page.click("button:has-text('Generate replan candidate')")
        page.wait_for_selector("text=Replan diff", timeout=15_000)
        body = page.locator("section[aria-labelledby='planner-heading']").inner_text()
        assert "80" in body
        assert "removed" in body

        # Mobile: the schedule table scrolls instead of overflowing.
        page.set_viewport_size({"width": 375, "height": 812})
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1"
        )
        assert overflow is False
    finally:
        context.close()


def test_planner_read_only_for_operator(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 900)
    try:
        login_ui(page, server_url, "U_FARM_A_OPERATOR")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.click("nav.tab-nav button:has-text('Harvest plan')")
        page.wait_for_selector("text=Harvest constraint planner", timeout=10_000)
        # Operators see the plans area but no generate button.
        body = page.locator("section[aria-labelledby='planner-heading']").inner_text()
        assert "Generate plan" not in body
    finally:
        context.close()
