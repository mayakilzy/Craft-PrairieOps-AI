"""P03 UI tests: the Weather/Crop tab of the farm portal.

Exercises the real server + built SPA at desktop and mobile widths:
signal freshness/provenance display, readiness confirmation, window
assessment with reasons, hypothetical scenario and the baseline
evaluation — with stale/missing states shown honestly.
"""

import datetime as dt

from test_shell_smoke import api_login, login_ui, page_at


def test_signals_tab_shows_freshness_and_provenance(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 900)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.click("nav.tab-nav button:has-text('Weather / crop')")
        page.wait_for_selector("text=Weather signals", timeout=10_000)
        page.wait_for_selector("text=Mode SYNTHETIC", timeout=10_000)  # data loaded

        # Seeded synthetic signal with honest state and source label.
        body = page.locator("section[aria-label='Weather and crop signals']").inner_text()
        assert "precip_probability" in body
        assert "AgentCraft synthetic demo" in body
        assert "Mode SYNTHETIC" in body
        # Refresh (authorized) produces a fresh signal row.
        page.click("button:has-text('Refresh source')")
        page.wait_for_selector("text=Source refreshed.", timeout=10_000)
        page.wait_for_selector(".badge-ok", timeout=10_000)  # FRESH after refresh

        # Readiness form: confirm READY for F1.
        page.select_option("form select >> nth=0", "F1")
        page.select_option("form select >> nth=1", "READY")
        page.click("button:has-text('Record readiness')")
        page.wait_for_selector("text=Readiness for F1 recorded as READY.", timeout=10_000)

        # Evaluate a forecast candidate: result badges and reasons appear.
        page.click("button:has-text('Evaluate forecast candidate')")
        page.wait_for_selector("text=FORECAST_CANDIDATE", timeout=10_000)
        body = page.locator("section[aria-label='Weather and crop signals']").inner_text()
        assert "SIGNAL_FRESH" in body
        assert "READINESS_CONFIRMED" in body
        assert "not execution-ready" in body

        # Hypothetical scenario: allowed, explicitly not execution-ready.
        page.fill("input[step='0.05']", "0.10")
        page.click("button:has-text('Run hypothetical')")
        page.wait_for_selector("text=HYPOTHETICAL", timeout=10_000)
        body = page.locator("section[aria-label='Weather and crop signals']").inner_text()
        assert "MANUAL_ASSUMPTION" in body
        assert "not execution-ready" in body

        # Baseline evaluation on the synthetic fixture: computed numbers.
        page.click("button:has-text('Run baseline on the synthetic fixture')")
        page.wait_for_selector("text=train rate", timeout=10_000)
        body = page.locator("section[aria-label='Weather and crop signals']").inner_text()
        assert "0.5" in body
        assert "0.25" in body
        assert "not proven agronomic accuracy" in body
    finally:
        context.close()


def test_signals_tab_stale_alert_and_mobile(browser, server_url, seed_module_db):
    # Advance the demo clock so the cached signal expires: the panel must
    # show the stale alert, not a dummy fresh value.
    session = api_login(server_url, "U_PLATFORM")
    csrf = session.cookies.get("prairieops_csrf")
    now = dt.datetime.fromisoformat(
        session.get(server_url + "/api/v1/demo/clock").json()["clock_now"]
    )
    session.post(
        server_url + "/api/v1/demo/clock",
        json={"now": (now + dt.timedelta(hours=4)).isoformat()},
        headers={"X-CSRF-Token": csrf},
    )
    page, context = page_at(browser, server_url, "/", 375, 812)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.click("nav.tab-nav button:has-text('Weather / crop')")
        page.wait_for_selector("text=Weather signals", timeout=10_000)
        # Wait for the data itself (not just the static heading) before
        # reading the panel — otherwise the alerts may not be rendered
        # yet and the assertion races the async fetch.
        page.wait_for_selector("text=Mode SYNTHETIC", timeout=10_000)
        page.wait_for_selector("text=signal is stale", timeout=10_000)
        body = page.locator("section[aria-label='Weather and crop signals']").inner_text()
        assert "signal is stale" in body
        assert "stale" in body  # state badge + alert, source retained
        assert "AgentCraft synthetic demo" in body
        # Mobile: the tables scroll inside their containers, no overflow.
        assert page.locator(".table-scroll").count() >= 1
    finally:
        context.close()


def test_signals_read_only_for_operator(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 900)
    try:
        login_ui(page, server_url, "U_FARM_A_OPERATOR")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.click("nav.tab-nav button:has-text('Weather / crop')")
        page.wait_for_selector("text=Weather signals", timeout=10_000)
        body = page.locator("section[aria-label='Weather and crop signals']").inner_text()
        assert "Refresh source" not in body  # manage-only action hidden
        assert "Record readiness" not in body
    finally:
        context.close()
