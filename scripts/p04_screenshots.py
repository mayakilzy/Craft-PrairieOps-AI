"""P04 evidence screenshots: the farm portal Harvest plan tab (desktop
schedule view + mobile) against a live PUBLIC-mode server with confirmed
windows — the honest operational flow."""

import sys
import tempfile
import threading
import time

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

import socket

import uvicorn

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
    result = page.evaluate(
        """
        async () => {
            const csrf = document.cookie.match(/prairieops_csrf=([^;]+)/)?.[1];
            const post = (path, body) => fetch(path, {
                method: 'POST', credentials: 'include',
                headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf},
                body: JSON.stringify(body),
            }).then(async r => ({status: r.status, body: await r.json()}));
            const get = (path) => fetch(path, {credentials: 'include'}).then(r => r.json());
            const now = new Date().toISOString();
            await post('/api/v1/signals/public/ingest', {
                source_name: 'ECCC manual download',
                license: 'Open Government Licence - Canada',
                records: [{variable: 'precip_probability', value: 0.2, unit: 'fraction',
                           issued_at: now, valid_from: '2027-09-15T13:30:00Z',
                           valid_to: '2027-09-15T18:30:00Z'}]});
            for (const f of ['F1', 'F2']) {
                await post('/api/v1/signals/readiness', {field_ref: f, status: 'READY'});
                await post('/api/v1/signals/windows/evaluate', {field_ref: f,
                    window_start: '2027-09-15T14:00:00Z',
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
            return 'ok';
        }
        """
    )
    assert result == "ok"
    page.click("nav.tab-nav button:has-text('Harvest plan')")
    page.click("button:has-text('Generate plan')")
    page.wait_for_selector("text=Plan candidate generated", timeout=15_000)
    page.wait_for_selector("h3:has-text('Plan plan-')", timeout=15_000)
    time.sleep(0.5)
    page.screenshot(path="docs/reports/assets_p04/planner_schedule_desktop.png", full_page=True)
    # Replan with a machine outage to show the diff view.
    page.select_option("select >> nth=0", "C1")
    page.fill("input[placeholder='slots, e.g. 1,2']", "0,1")
    page.click("button:has-text('Generate replan candidate')")
    page.wait_for_selector("text=Replan diff", timeout=15_000)
    time.sleep(0.4)
    page.screenshot(path="docs/reports/assets_p04/planner_replan_diff_desktop.png", full_page=True)
    # Mobile viewport of the plan list.
    page.set_viewport_size({"width": 375, "height": 812})
    time.sleep(0.4)
    page.screenshot(path="docs/reports/assets_p04/planner_mobile.png", full_page=True)
    browser.close()
server.should_exit = True
print("screenshots captured")
