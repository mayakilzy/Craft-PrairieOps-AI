#!/usr/bin/env python3
"""Capture P02 UI screenshots (farm digital twin evidence) at desktop and mobile widths.

Starts the real server (API + built SPA) on a free port against a seeded
temporary database, signs the farm owner in through the real login form and
saves PNGs under docs/reports/assets_p02/. Run from the repository root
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

OUT = REPO_ROOT / "docs" / "reports" / "assets_p02"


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
            return file

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()

                # Desktop (1280×800): twin map + summary, resources, import wizard.
                ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                login_page = ctx.new_page()
                login(login_page, base, "U_FARM_A_OWNER")
                login_page.close()
                snap(ctx, "/farm", "farm_twin_desktop")

                page = ctx.new_page()
                page.goto(base + "/farm", wait_until="networkidle")
                page.get_by_role("button", name="Resources & work").click()
                page.wait_for_selector("#resources-heading", timeout=10_000)
                page.wait_for_timeout(400)
                file = OUT / "farm_resources_desktop.png"
                page.screenshot(path=str(file), full_page=True)
                captured.append(file)
                page.close()

                page = ctx.new_page()
                page.goto(base + "/farm", wait_until="networkidle")
                page.get_by_role("button", name="Import / export").click()
                page.wait_for_selector("#import-heading", timeout=10_000)
                page.get_by_role("button", name="Insert documented example").click()
                page.get_by_role("button", name="Preview (writes nothing)").click()
                page.wait_for_selector("[data-testid='import-preview']", timeout=10_000)
                page.wait_for_timeout(400)
                file = OUT / "farm_import_preview_desktop.png"
                page.screenshot(path=str(file), full_page=True)
                captured.append(file)
                page.close()
                ctx.close()

                # Mobile (375×667): twin and resources responsive.
                ctx = browser.new_context(viewport={"width": 375, "height": 667})
                login_page = ctx.new_page()
                login(login_page, base, "U_FARM_A_OWNER")
                login_page.close()
                snap(ctx, "/farm", "farm_twin_mobile")

                page = ctx.new_page()
                page.goto(base + "/farm", wait_until="networkidle")
                page.get_by_role("button", name="Resources & work").click()
                page.wait_for_selector("#resources-heading", timeout=10_000)
                page.wait_for_timeout(400)
                file = OUT / "farm_resources_mobile.png"
                page.screenshot(path=str(file), full_page=True)
                captured.append(file)
                page.close()
                ctx.close()

                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=5)

        for file in captured:
            print(f"captured {file}")
        return 0 if all(f.stat().st_size > 0 for f in captured) else 1


if __name__ == "__main__":
    sys.exit(main())
