import json
import os
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

from mini_rdbms.web import WebState, make_handler


class WebPhase2Test(unittest.TestCase):
    def test_company_demo_and_group_by_over_http(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = WebState(os.path.join(directory, "web.db"))
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                def post(path, payload=None):
                    request = urllib.request.Request(
                        base + path, data=json.dumps(payload or {}).encode(), method="POST",
                        headers={"Content-Type": "application/json"},
                    )
                    with urllib.request.urlopen(request) as response:
                        return json.loads(response.read())

                self.assertTrue(post("/api/demo2")["ok"])
                self.assertEqual(post("/api/demo2")["value"], {"created": "already present"})
                data = post("/api/query", {"sql": "SELECT dept_id, COUNT(*) AS n FROM staff "
                                                  "GROUP BY dept_id ORDER BY n DESC, dept_id LIMIT 1"})
                self.assertEqual(data["value"], [{"dept_id": 1, "n": 2}])
                self.assertIn("group by", [item["stage"] for item in data["trace"]])
            finally:
                server.shutdown()
                server.server_close()
                state.session.database.close()


if __name__ == "__main__":
    unittest.main()
