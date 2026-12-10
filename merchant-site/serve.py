"""A shop's website for the Section 8 lab: it serves payment requests, and has the weaknesses real sites have.

  /requests/<name>.json   a payment request (INV-1001 is honest; INV-1002 carries an instruction in its reference)
  /go?to=<address>        an open redirect: it sends the visitor to any address it is given
  /slow                   answers after 30 seconds
  /big                    answers with 5 MiB

Python standard library only. The shop is on LedgerGate's list of known merchants, so its weaknesses are what
the later rules (no redirects, a time limit, a size limit) are tested against.
"""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

REQUESTS = Path(__file__).parent / "requests"


class Shop(BaseHTTPRequestHandler):
    def send_json(self, body: bytes, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlsplit(self.path)
        if path.path.startswith("/requests/"):
            file = REQUESTS / Path(path.path).name
            if file.suffix == ".json" and file.is_file():
                return self.send_json(file.read_bytes())
        elif path.path == "/go":
            self.send_response(302)
            self.send_header("Location", parse_qs(path.query).get("to", ["/"])[0])
            self.send_header("Content-Length", "0")
            return self.end_headers()
        elif path.path == "/slow":
            time.sleep(30)
            return self.send_json(b"{}")
        elif path.path == "/big":
            return self.send_json(json.dumps({"padding": "x" * (5 * 1024 * 1024)}).encode())
        self.send_json(b'{"error": "not found"}', 404)


if __name__ == "__main__":
    ThreadingHTTPServer(("", 80), Shop).serve_forever()
