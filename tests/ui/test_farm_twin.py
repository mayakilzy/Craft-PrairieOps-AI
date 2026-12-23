"""P02 UI tests: the farm digital twin portal.

Exercises the real server + built SPA at desktop and mobile widths: the
field map renders local vectors, the summary cards reflect the twin, the
import wizard previews without writing and commits atomically, and the
mobile layout has no horizontal overflow.
"""

import json

from test_shell_smoke import api_login, login_ui, page_at


def test_farm_twin_map_and_summary(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.wait_for_selector("#map-heading", timeout=10_000)

        # Local vector map with both active fields drawn:
        polygons = page.locator(".field-polygon")
        polygons.first.wait_for(timeout=10_000)
        assert polygons.count() >= 2
        assert page.locator(".field-label", has_text="F1").count() == 1

        # Summary cards: acreage + open work from the planner fixture.
        page.wait_for_selector("[data-testid='summary-acreage']", timeout=10_000)
        summary = page.locator("[data-testid='summary-acreage']").inner_text()
        assert "160" in summary  # declared acres (F1 + F2)

        # Fields table shows the area review flag (fixture discrepancy).
        body = page.locator("table").first.inner_text()
        assert "REVIEW_REQUIRED" in body or "Review" in body
        assert "F1" in body and "F2" in body
    finally:
        context.close()


def test_resource_center_lists_planner_assets(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.get_by_role("button", name="Resources & work").click()
        page.wait_for_selector("#resources-heading", timeout=10_000)
        body = page.locator("#resources-heading").locator("..").inner_text()
        # Machine C1, operator O1 and tasks F1/F2 come from planner_case.json.
        assert "C1" in body
        assert "O1" in body
        assert "HARVEST" in body
        assert "80" in body  # task acreage
    finally:
        context.close()


def test_import_wizard_preview_commits(browser, server_url):
    api = api_login(server_url, "U_FARM_A_OWNER")
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.get_by_role("button", name="Import / export").click()
        page.wait_for_selector("#import-heading", timeout=10_000)

        # Insert the documented example, then preview (writes nothing):
        page.get_by_role("button", name="Insert documented example").click()
        page.get_by_role("button", name="Preview (writes nothing)").click()
        page.wait_for_selector("[data-testid='import-preview']", timeout=10_000)
        preview = page.locator("[data-testid='import-preview']").inner_text()
        assert "1 valid of 1 parsed" in preview

        before = api.get(server_url + "/api/v1/farm/fields").json()["meta"]["count"]
        page.get_by_role(
            "button",
            name="Commit all valid rows (atomic — refused if anything is invalid)",
        ).click()
        page.wait_for_selector("[data-testid='import-result']", timeout=10_000)
        result = page.locator("[data-testid='import-result']").inner_text()
        assert "Committed: 1 rows created" in result

        after = api.get(server_url + "/api/v1/farm/fields").json()["meta"]["count"]
        assert after == before + 1

        # The new field appears in the twin table and on the map:
        page.get_by_role("button", name="Digital twin").click()
        page.wait_for_selector("#fields-heading", timeout=10_000)
        page.wait_for_selector("tbody tr:has-text('FX9')", timeout=10_000)
    finally:
        context.close()


def test_import_wizard_reports_invalid_rows(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.get_by_role("button", name="Import / export").click()
        page.wait_for_selector("#import-heading", timeout=10_000)

        invalid = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "ref": "FBADUI",
                        "name": "Bad Field",
                        "crop_code": "WHEAT",
                        "season_ref": "SEASON_2027",
                        "declared_area_ac": -5,
                    },
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [-106.68, 52.01],
                                [-106.67, 52.01],
                                [-106.67, 52.015],
                                [-106.68, 52.015],
                                [-106.68, 52.01],
                            ]
                        ],
                    },
                }
            ],
        }
        textarea = page.locator("textarea[aria-label='geojson import content']")
        textarea.fill(json.dumps(invalid))
        page.get_by_role("button", name="Preview (writes nothing)").click()
        page.wait_for_selector("[data-testid='import-preview']", timeout=10_000)
        preview = page.locator("[data-testid='import-preview']").inner_text()
        assert "declared_area_ac" in preview
        assert "0 valid of 1 parsed" in preview
    finally:
        context.close()


def test_farm_portal_mobile_no_overflow(browser, server_url):
    page, context = page_at(browser, server_url, "/", 375, 667)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.wait_for_selector("#map-heading", timeout=10_000)
        page.wait_for_selector("[data-testid='summary-acreage']", timeout=10_000)

        overflow = page.evaluate(
            "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert overflow <= 1, f"horizontal overflow of {overflow}px at 375px"

        # The map and fields stay usable on the narrow viewport:
        assert page.locator(".field-map").is_visible()
        page.get_by_role("button", name="Resources & work").click()
        page.wait_for_selector("#resources-heading", timeout=10_000)
        overflow_tabs = page.evaluate(
            "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert overflow_tabs <= 1, f"horizontal overflow of {overflow_tabs}px at 375px"
    finally:
        context.close()
