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
    p.set_default_timeout(3000)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.on("dialog", lambda d: d.accept("fresh" if "database name" in d.message else "1000"))
    p.goto("http://127.0.0.1:" + str(server.server_port))

    def wait(q, v):
        p.locator(q).get_by_text(v, exact=False).first.wait_for()

    def click(t):
        p.get_by_role("button", name=t, exact=True).first.click()

    wait("#tabs", "Query 1")
    p.click("#create")
    wait("#tabs", "Query 2")
    p.click("#sample")
    wait("#schema", "staff")
    p.click("#run")
    wait("#output", "Systems")
    click("E2")
    wait("#details", "HASH JOIN")
    p.fill("#sql", "select name from staff where name = 'Asha; MiXeD';")
    p.click("#format")
    assert "'Asha; MiXeD'" in p.input_value("#sql")
    p.click("#analyze")
    wait("#output", "FULL_SCAN")
    p.fill(
        "#sql",
        "CREATE INDEX salary_ix ON staff (salary) USING BTREE; SELECT * FROM staff WHERE salary > 70000;",
    )
    p.click("#script")
    wait("#summary", "BTREE_RANGE")
    click("E4")
    wait("#details", "Slot")
    click("Indexes")
    wait("#details", "Leaf")
    click("Begin")
    wait("header", "Transaction")
    click("+ Tab")
    wait("#tabs", "Query 3")
    assert p.inner_text("#mode") == "Auto-commit"
    click("Query 2 •")
    click("Rollback")
    wait("header", "Auto-commit")
    p.click("#bench")
    wait("#output", "HASH_LOOKUP")
    p.click("#lab")
    wait("#output", "deadlock victim")
    p.select_option("#database", "test")
    wait("#tabs", "Query 4")
    wait("#schema", "Tables  ·  0")
    assert not errors, errors
    print("Browser passed")
    b.close()
    server.shutdown()
    state.cleanup(True)
