"""P05 evidence screenshots: the farm portal Economics & decisions tab
(desktop comparator with the fixture scenario + mobile) against a live
PUBLIC-mode server — modeled numbers, honest labels."""

import socket
import sys
import tempfile
import threading
import time

import uvicorn

sys.path.insert(0, ".")
sys.path.insert(0, "tests/ui")

from alembic import command
from alembic.config import Config
from playwright.sync_api import sync_playwright

from api.app.config import Settings
from api.app.db import Base, create_engine_for, create_session_factory
from api.app.main import create_app
from api.app.modules.demo.seeding import seed_database
from api.app.paths import repo_root

db_dir = tempfile.mkdtemp()
db = f"sqlite:///{db_dir}/shots.db"
engine = create_engine_for(db)
Base.metadata.create_all(engine)
command.upgrade(Config("alembic.ini"), "head")
factory = create_session_factory(database_url=db)
with factory() as session:
    seed_database(session, repo_root())
    session.commit()

app = create_app(Settings(database_url=db, signals_mode="PUBLIC"))
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
threading.Thread(target=server.run, daemon=True).start()
time.sleep(1.5)
base = f"http://127.0.0.1:{port}"

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_context(viewport={"width": 1280, "height": 950}).new_page()
    page.goto(base + "/login")
    page.fill("#login-ref", "U_FARM_A_OWNER")
    page.fill("#login-password", "demo-U_FARM_A_OWNER")
    page.click("button[type=submit]")
    page.wait_for_selector(".user-chip")
    page.goto(base + "/farm", wait_until="networkidle")
    page.click("nav.tab-nav button:has-text('Economics & decisions')")
    # The fixture scenario: 400/100 ac, 3500 CAD service, 40 CAD/ac, p=.4
    # (the panel defaults) → CAD 6400 vs 5100, modeled advantage 1300.
    page.click("button:has-text('Compare')")
    page.wait_for_selector("text=Modeled advantage: 1300.00 CAD", timeout=15_000)
    page.wait_for_selector("text=Sensitivity across event probabilities", timeout=15_000)
    time.sleep(0.4)
    page.screenshot(path="docs/reports/assets_p05/economics_comparator_desktop.png", full_page=True)
    # The outcome ledger with one actual observation beside the modeled note.
    page.click("nav.tab-nav button:has-text('Outcomes ledger')")
    page.get_by_label("Task", exact=True).fill("F1")
    page.get_by_label("Completed acres").fill("40")
    page.get_by_label("Evidence").select_option("INVOICE")
    page.click("button:has-text('Record actual observation')")
    page.wait_for_selector("td:text-is('40')", timeout=15_000)
    time.sleep(0.4)
    page.screenshot(path="docs/reports/assets_p05/economics_ledger_desktop.png", full_page=True)
    # Mobile viewport of the comparator.
    page.click("nav.tab-nav button:has-text('Cost comparator')")
    page.set_viewport_size({"width": 375, "height": 812})
    time.sleep(0.4)
    page.screenshot(path="docs/reports/assets_p05/economics_mobile.png", full_page=True)
    browser.close()
server.should_exit = True
print("screenshots captured")
