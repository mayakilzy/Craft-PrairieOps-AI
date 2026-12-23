#!/usr/bin/env python3
"""Capture P01 UI screenshots (governance evidence) at desktop and mobile widths.

Starts the real server (API + built SPA) on a free port against a seeded
temporary database, signs demo personas in through the real login form and
saves PNGs under docs/reports/assets_p01/. Run from the repository root
after `npm run build`.
"""

import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import uvicorn
from playwright.sync_api import sync_playwright

from api.app.config import Settings
from api.app.db import create_session_factory
from api.app.main import create_app
from api.app.modules.demo.seeding import seed_database
from api.app.paths import repo_root

OUT = REPO_ROOT / "docs" / "reports" / "assets_p01"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def login(page, base: str, ref: str) -> None:
    page.goto(f"{base}/login", wait_until="networkidle")
    page.fill("#login-ref", ref)
    page.fill("#login-password", f"demo-{ref}")
    page.click("button[type=submit]")
    page.wait_for_selector(".user-chip", timeout=10_000)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        db_url = f"sqlite:///{tmp}/shots.db"
        from alembic import command
        from alembic.config import Config

        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))

        os.environ["PRAIRIEOPS_DATABASE_URL"] = db_url
        command.upgrade(cfg, "head")
        factory = create_session_factory(database_url=db_url)
        with factory() as session:
            seed_database(session, repo_root())
            session.commit()

        app = create_app(Settings(database_url=db_url))
        port = free_port()
        base = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)

        OUT.mkdir(parents=True, exist_ok=True)
        captured: list[Path] = []

        def snap(context, path: str, name: str):
            page = context.new_page()
            page.goto(base + path, wait_until="networkidle")
            page.wait_for_timeout(400)
            file = OUT / f"{name}.png"
            page.screenshot(path=str(file), full_page=True)
            captured.append(file)
            page.close()

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()

                # 1) Login page (desktop + mobile).
                ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                snap(ctx, "/login", "login_desktop")
                ctx.close()

                ctx = browser.new_context(viewport={"width": 375, "height": 667})
                snap(ctx, "/login", "login_mobile")
                ctx.close()

                # 2) Farm owner: scoped farm portal + governance page.
                ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                login_page = ctx.new_page()
                login(login_page, base, "U_FARM_A_OWNER")
                login_page.close()
                snap(ctx, "/farm", "farm_owner_desktop")
                snap(ctx, "/governance", "governance_owner_desktop")
                ctx.close()

                # 3) Governance on mobile (responsive check).
                ctx = browser.new_context(viewport={"width": 375, "height": 667})
                login_page = ctx.new_page()
                login(login_page, base, "U_FARM_A_OWNER")
                login_page.close()
                snap(ctx, "/governance", "governance_owner_mobile")
                ctx.close()

                # 4) Operator: honest permission-denied states.
                ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                login_page = ctx.new_page()
                login(login_page, base, "U_FARM_A_OPERATOR")
                login_page.close()
                snap(ctx, "/governance", "governance_operator_denied")
                ctx.close()

                # 5) Provider: consent grant flow — received panel with data.
                #    A grant is created through the real API as the farm owner,
                #    then the provider sees the scoped shared view.
                import requests

                api = requests.Session()
                res = api.post(
                    f"{base}/api/v1/auth/login",
                    json={
                        "ref": "U_FARM_A_OWNER",
                        "password": "demo-U_FARM_A_OWNER",
                    },
                    timeout=5,
                )
                assert res.status_code == 200
                csrf = api.cookies.get("prairieops_csrf")
                res = api.post(
                    f"{base}/api/v1/governance/consent",
                    json={
                        "purpose": "SERVICE",
                        "recipient_org_ref": "IND_A",
                        "field_refs": ["F1"],
                        "categories": ["request_summary"],
                        "expires_at": "2027-06-01T00:00:00+00:00",
                    },
                    headers={"X-CSRF-Token": csrf},
                    timeout=5,
                )
                assert res.status_code == 200, res.text

                ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                login_page = ctx.new_page()
                login(login_page, base, "U_IND_A_DISPATCH")
                login_page.close()
                page = ctx.new_page()
                page.goto(f"{base}/industrial", wait_until="networkidle")
                page.wait_for_selector("#received-heading", timeout=10_000)
                page.get_by_role("button", name="View shared data").click()
                page.wait_for_selector(".shared-view ul li", timeout=10_000)
                file = OUT / "provider_shared_view.png"
                page.screenshot(path=str(file), full_page=True)
                captured.append(file)
                page.close()
                ctx.close()

                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=5)

        print(f"captured {len(captured)} screenshots:")
        for file in captured:
            size = file.stat().st_size
            assert size > 1000, f"suspiciously small screenshot: {file}"
            print(f"  {file.name} ({size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
