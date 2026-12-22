#!/usr/bin/env python3
"""Capture P00 UI screenshots (T04 evidence) at desktop and mobile widths.

Starts the real server (API + built SPA) on a free port against a seeded
temporary database, visits the portal routes and saves PNGs under
docs/reports/assets_p00/. Run from the repository root after `npm run build`.
"""

import socket
import sys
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

OUT = REPO_ROOT / "docs" / "reports" / "assets_p00"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main() -> int:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        db_url = f"sqlite:///{tmp}/shots.db"
        from alembic import command
        from alembic.config import Config

        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        import os

        os.environ["PRAIRIEOPS_DATABASE_URL"] = db_url
        command.upgrade(cfg, "head")
        factory = create_session_factory(database_url=db_url)
        with factory() as session:
            seed_database(session, repo_root())
            session.commit()

        app = create_app(Settings(database_url=db_url))
        port = free_port()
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
        shots = [
            ("/", "home", 1280, 800),
            ("/farm", "farm_desktop", 1280, 800),
            ("/farm", "farm_mobile", 375, 667),
            ("/industrial", "industrial_desktop", 1280, 800),
            ("/regional", "regional_desktop", 1280, 800),
            ("/regional", "regional_mobile", 375, 667),
            ("/robotics", "robotics_desktop", 1280, 800),
        ]
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for path, name, width, height in shots:
                context = browser.new_context(viewport={"width": width, "height": height})
                page = context.new_page()
                page.goto(f"http://127.0.0.1:{port}{path}", wait_until="networkidle")
                page.screenshot(path=str(OUT / f"{name}.png"), full_page=False)
                context.close()
            browser.close()

        server.should_exit = True
        thread.join(timeout=5)

    for f in sorted(OUT.glob("*.png")):
        print(f"{f.name}: {f.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
