"""HTTP server handler serving REST API endpoints and static SPA assets."""

from __future__ import annotations

import json
import mimetypes
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .config import PUBLIC_DIR, SESSION_COOKIE_NAME, SESSION_TTL_HOURS
from .routes import dispatch_api, get_user_by_token

MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MB cap (supports canvas signature data URLs)


class AppRequestHandler(BaseHTTPRequestHandler):
    server_version = "DonationInventoryTracker/1.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        print(f"[{self.log_date_time_string()}] {self.client_address[0]} {format % args}")

    def _add_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")

    def _extract_token(self) -> str | None:
        auth_header = self.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            tok = auth_header[7:].strip()
            if tok:
                return tok
        cookie_hdr = self.headers.get("Cookie", "")
        if cookie_hdr:
            cookies = SimpleCookie()
            cookies.load(cookie_hdr)
            morsel = cookies.get(SESSION_COOKIE_NAME)
            if morsel and morsel.value:
                return morsel.value
        return None

    def _read_json_body(self) -> dict:
        length_str = self.headers.get("Content-Length", "0")
        try:
            length = int(length_str)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise ValueError("Request payload is too large.")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _handle(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)

        if path.startswith("/api/"):
            body = {}
            if method in {"POST", "PUT", "PATCH"}:
                try:
                    body = self._read_json_body()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json({"error": f"Invalid JSON payload: {exc}"}, 400)
                    return

            token = self._extract_token()
            user = get_user_by_token(token)
            status, content_type, data, extra_headers = dispatch_api(method, path, query, body, user, token)

            if content_type.startswith("application/json"):
                self._send_json(data, status, extra_headers)
            else:
                self.send_response(status)
                self._add_security_headers()
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                for k, v in extra_headers.items():
                    if not k.startswith("_"):
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)
            return

        # Serve static assets from public/
        if method not in {"GET", "HEAD"}:
            self._send_json({"error": "Method not allowed."}, 405)
            return
        self._serve_static(path, head_only=(method == "HEAD"))

    def _send_json(self, payload: dict, status: int = 200, extra_headers: dict[str, str] | None = None) -> None:
        encoded = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self._add_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            if "_set_session_cookie" in extra_headers:
                tok = extra_headers["_set_session_cookie"]
                max_age = SESSION_TTL_HOURS * 3600
                self.send_header(
                    "Set-Cookie",
                    f"{SESSION_COOKIE_NAME}={tok}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}",
                )
            if "_clear_session_cookie" in extra_headers:
                self.send_header(
                    "Set-Cookie",
                    f"{SESSION_COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0",
                )
            for k, v in extra_headers.items():
                if not k.startswith("_"):
                    self.send_header(k, v)
        self.end_headers()
        self.wfile.write(encoded)

    def _serve_static(self, req_path: str, head_only: bool = False) -> None:
        public_root = Path(PUBLIC_DIR).resolve()
        rel = req_path.lstrip("/") or "index.html"
        target = (public_root / rel).resolve()
        # Prevent path traversal outside public/
        if not str(target).startswith(str(public_root)):
            self._send_json({"error": "Forbidden"}, 403)
            return
        if not target.is_file():
            # SPA fallback for client-side routes without file extensions
            if "." not in Path(rel).name:
                target = public_root / "index.html"
            else:
                self._send_json({"error": "File not found"}, 404)
                return

        mime, _ = mimetypes.guess_type(str(target))
        content_type = mime or "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type += "; charset=utf-8"
        raw = target.read_bytes()
        self.send_response(200)
        self._add_security_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if not head_only:
            self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        self._handle("GET")

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle("HEAD")

    def do_POST(self) -> None:  # noqa: N802
        self._handle("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._handle("PUT")

    def do_PATCH(self) -> None:  # noqa: N802
        self._handle("PATCH")

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle("DELETE")


def create_server(host: str, port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), AppRequestHandler)
