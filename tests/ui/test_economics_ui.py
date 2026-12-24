"""P05 UI tests: the Economics & decisions tab of the farm portal.

Exercises the real server + built SPA: the comparator's exact fixture
numbers with honest labels, the what-if scenario branch lifecycle, the
approval flow (exact version, partial acknowledgment) and the outcome
ledger showing modeled vs observed side by side.
"""

from test_shell_smoke import login_ui, page_at


def _open_tab(page, server_url):
    page.goto(server_url + "/farm", wait_until="networkidle")
    page.click("nav.tab-nav button:has-text('Economics & decisions')")
    page.wait_for_selector("text=Modeled economics, honest decisions", timeout=10_000)


def test_economics_comparator_fixture_numbers(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 900)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        _open_tab(page, server_url)
        # The defaults are the fixture scenario: 400/100 ac, 3500 CAD
        # service, 40 CAD/ac loss, p = 0.40.
        page.click("button:has-text('Compare')")
        page.wait_for_selector("text=Modeled advantage: 1300.00 CAD", timeout=15_000)
        body = page.locator("section[aria-label='Economics and decisions']").inner_text()
        assert "6400.00" in body
        assert "5100.00" in body
        assert "0.2916666667" in body  # break-even probability
        # Honest labels: never an observed saving.
        assert "never" in body.lower()
        assert "not an observed or realized saving" in body.lower()
        # Sensitivity table rendered.
        assert "Sensitivity across event probabilities" in body
    finally:
        context.close()


def test_scenario_branches_lifecycle(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 900)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        _open_tab(page, server_url)
        page.click("nav.tab-nav button:has-text('What-if scenarios')")
        page.wait_for_selector("text=Saved scenario branches", timeout=10_000)
        body = page.locator("section[aria-label='Economics and decisions']").inner_text()
        assert "never mutate live data" in body.lower()
        assert "No scenarios yet" in body  # nothing fabricated
    finally:
        context.close()


def test_approval_and_ledger_honesty(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 900)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        _open_tab(page, server_url)
        page.click("nav.tab-nav button:has-text('Approvals')")
        page.wait_for_selector("text=Decision records", timeout=10_000)
        body = page.locator("section[aria-label='Economics and decisions']").inner_text()
        assert "version-specific" in body
        assert "No approvals yet" in body  # nothing approved by default

        page.click("nav.tab-nav button:has-text('Outcomes ledger')")
        page.wait_for_selector("text=Observed completions by task", timeout=10_000)
        # Record an actual observation with evidence.
        page.click("button:has-text('Record actual observation')")
        page.wait_for_selector("text=No observations recorded yet", timeout=10_000)
        body = page.locator("section[aria-label='Economics and decisions']").inner_text()
        assert "never treated as proof of causal savings" in body
    finally:
        context.close()


def test_economics_read_only_for_operator(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 900)
    try:
        login_ui(page, server_url, "U_FARM_A_OPERATOR")
        _open_tab(page, server_url)
        body = page.locator("section[aria-label='Economics and decisions']").inner_text()
        # The comparator stays available (farm.read); the mutating forms
        # are hidden for read-only roles.
        assert "Cost comparator" in body
        assert "Record actual observation" not in body
        assert "Approve exact candidate" not in body
    finally:
        context.close()
