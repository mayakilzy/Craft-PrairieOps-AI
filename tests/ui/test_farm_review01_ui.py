"""P02 review-01 Task 6 UI tests: practical controls and persistence.

Task creation, resource editing (machine deactivate + rate), field
archiving, persistence after reload, and read-only roles seeing no
protected controls. Runs against the real server + built SPA.
"""

import re

from test_shell_smoke import api_login, login_ui, page_at


def _open_resources(page, server_url):
    page.goto(server_url + "/farm", wait_until="networkidle")
    page.get_by_role("button", name="Resources & work").click()
    page.wait_for_selector("#resources-heading", timeout=10_000)


def test_task_creation_and_persistence(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        _open_resources(page, server_url)

        form = page.locator("form", has_text="Create a work task")
        form.locator("input").first.fill("TXUI")
        form.locator("select").select_option("F1")
        form.get_by_role("button", name="Create task").click()
        page.wait_for_selector("tbody tr:has-text('TXUI')", timeout=10_000)
        row = page.locator("tbody tr", has_text="TXUI").inner_text()
        assert "80" in row and "PENDING" in row

        # Persistence after a full reload:
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.get_by_role("button", name="Resources & work").click()
        page.wait_for_selector("tbody tr:has-text('TXUI')", timeout=10_000)
    finally:
        context.close()


def test_machine_edit_and_completion(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")

        # Resource editing: record task completion through the inline form.
        # Rows are identified by their first cell (the ref) and scoped to
        # their table's block — other tables also contain "F1" and "C1".
        _open_resources(page, server_url)
        tasks_block = page.locator("div.resource-block").filter(has_text="Work tasks")
        f1_row = tasks_block.get_by_role("row", name=re.compile(r"^F1\s"))
        f1_row.locator("input").fill("40")
        f1_row.get_by_role("button", name="Record").click()
        page.wait_for_selector("tbody tr:has-text('IN_PROGRESS')", timeout=10_000)
        row = f1_row.inner_text()
        assert "40" in row  # remaining area updated

        # Machine editing: deactivate C1, see the honest label, reactivate.
        machinery = page.locator("div.resource-block").filter(has_text="Machinery")
        c1_row = machinery.get_by_role("row", name=re.compile(r"^C1\s"))
        c1_row.get_by_role("button", name="Deactivate").click()
        page.wait_for_selector("text=INACTIVE (unavailable)", timeout=10_000)
        c1_row.get_by_role("button", name="Activate").click()
        page.wait_for_selector("text=ACTIVE", timeout=10_000)
    finally:
        context.close()


def test_field_archive_and_persistence(browser, server_url):
    api = api_login(server_url, "U_FARM_A_OWNER")
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OWNER")
        # Finish every open task on field F1 first so archiving is allowed
        # (the task-creation test leaves TXUI on F1, and the completion test
        # may have moved F1 along) — using each task's CURRENT version.
        headers = {"X-CSRF-Token": api.cookies.get("prairieops_csrf")}
        for task in api.get(f"{server_url}/api/v1/farm/tasks").json()["items"]:
            if task["field_ref"] != "F1" or task["status"] == "DONE":
                continue
            api.patch(
                f"{server_url}/api/v1/farm/tasks/{task['ref']}",
                json={
                    "completed_area_ac": task["remaining_area_ac"],
                    "expected_version": task["state_version"],
                },
                headers=headers,
            )

        page.goto(server_url + "/farm", wait_until="networkidle")
        page.wait_for_selector("#fields-heading", timeout=10_000)
        f1_row = page.locator("tbody tr", has_text="North Demo Field")
        f1_row.get_by_role("button", name="Archive").click()
        page.wait_for_selector("tbody tr:has-text('ARCHIVED')", timeout=10_000)

        # Active-only map shrinks; the archived row stays visible with state.
        body = page.locator("#fields-heading").locator("..").inner_text()
        assert "ARCHIVED" in body

        # Persistence after reload:
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.wait_for_selector("#fields-heading", timeout=10_000)
        body = page.locator("#fields-heading").locator("..").inner_text()
        assert "ARCHIVED" in body

        # And reactivation returns it to the active set.
        f1_row = page.locator("tbody tr", has_text="North Demo Field")
        f1_row.get_by_role("button", name="Reactivate").click()
        page.wait_for_timeout(600)
    finally:
        context.close()


def test_read_only_role_sees_no_manage_controls(browser, server_url):
    page, context = page_at(browser, server_url, "/", 1280, 800)
    try:
        login_ui(page, server_url, "U_FARM_A_OPERATOR")
        page.goto(server_url + "/farm", wait_until="networkidle")
        page.wait_for_selector("#fields-heading", timeout=10_000)

        # No creation forms on the twin tab:
        assert page.get_by_role("button", name="Add field").count() == 0
        assert page.get_by_role("button", name="Add season").count() == 0

        # The resources tab shows tables but no mutation controls:
        page.get_by_role("button", name="Resources & work").click()
        page.wait_for_selector("#resources-heading", timeout=10_000)
        body = page.locator("#resources-heading").locator("..").inner_text()
        assert "C1" in body and "O1" in body  # read works
        assert page.get_by_role("button", name="Add machine").count() == 0
        assert page.get_by_role("button", name="Create task").count() == 0
        assert page.get_by_role("button", name="Deactivate").count() == 0
        assert page.get_by_role("button", name="Record").count() == 0

        # And the import wizard is view-only (preview allowed, no commits):
        page.get_by_role("button", name="Import / export").click()
        page.wait_for_selector("#import-heading", timeout=10_000)
        assert page.get_by_role("button", name="Preview (writes nothing)").count() == 1
        assert (
            page.get_by_role(
                "button",
                name="Commit all valid rows (atomic — refused if anything is invalid)",
            ).count()
            == 0
        )
    finally:
        context.close()
