"""Optional end-to-end smoke test using Playwright and a temporary database."""

import shutil
import tempfile, threading
from http.server import ThreadingHTTPServer
from mini_rdbms.web import WebState, make_handler
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    state = WebState(tmp + "/test.db")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    b = pw.chromium.launch(executable_path=shutil.which("chromium"))
    p = b.new_page(viewport={"width": 1280, "height": 760})
    p.set_default_timeout(8000)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.on(
        "dialog",
        lambda d: d.accept("fresh" if "database name" in d.message else "1000"),
    )
    p.goto("http://127.0.0.1:" + str(server.server_port))

    def wait(q, v):
        p.locator(q).get_by_text(v, exact=False).first.wait_for()

    def click(t):
        p.get_by_role("button", name=t, exact=True).first.click()

    wait("#connection", "connected")
    assert p.title() == "Mini RDBMS"
    assert p.locator(".walkthrough .schema-item").count() == 4
    click("Create demo data")
    wait("#schema", "students")
    click("Select adults")
    wait("#result", "Alice")
    assert not p.locator(".signal").count()
    click("Explain")
    for stage in ("Parsing", "Transactions", "Optimizer", "Storage"):
        wait(".walkthrough", stage)
        p.locator(".playing").filter(has_text=stage).wait_for()
    wait("#trace", "Plan only")
    p.locator(".signal").wait_for(state="detached")
    p.fill(
        "#sql",
        "CREATE INDEX ages ON students (age) USING BTREE; /* step */ explain analyze SELECT * FROM students WHERE age >= 18;",
    )
    click("Run SQL")
    wait("#result", "BTREE_RANGE")
    wait("#trace", "Record fetches: 1")
    click("Begin")
    wait("#connection", "transaction active")
    click("Rollback")
    wait("#connection", "connected")
    click("Create company data")
    wait("#schema", "staff")
    click("Explain a JOIN")
    wait("#result", "HASH JOIN")
    p.locator(".playing").wait_for()
    click("JOIN")
    wait("#result", "Meera")
    assert not p.locator(".signal").count()
    click("Insert row")
    wait("#result", '"affected": 1')
    click("Run SQL")
    wait("#result", "duplicate primary key")
    p.select_option("#database", "")
    wait("#connection", "fresh.db")
    wait("#schema", "No tables yet")
    p.fill("#sql", "CREATE TABLE items (id INT); BEGIN; INSERT INTO items VALUES (42);")
    click("Run SQL")
    wait("#connection", "transaction active")
    p.select_option("#database", "test")
    wait("#result", "before switching")
    assert p.input_value("#database") == "fresh"
    click("End")
    wait("#connection", "connected")
    p.select_option("#database", "test")
    wait("#schema", "students")
    p.select_option("#database", "fresh")
    wait("#schema", "items")
    p.fill("#sql", "SELECT * FROM items")
    click("Run SQL")
    wait("#result", "42")
    assert not errors, errors
    print("Browser passed")
    b.close()
    server.shutdown()
    state.cleanup(True)
