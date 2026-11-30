from __future__ import annotations

import html
import secrets
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

GITHUB_NEW_TOKEN_URL = (
    "https://github.com/settings/tokens/new?description=Decky+Sync&scopes=repo"
)


def detect_lan_ip() -> str:
    """Determine the Steam Deck's local LAN IP without sending network packets."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("1.1.1.1", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        resolved = socket.gethostbyname(socket.gethostname())
        if resolved and not resolved.startswith("127."):
            return resolved
    except OSError:
        pass
    return "127.0.0.1"


def _render_setup_page(
    *,
    pin: str,
    repo_name: str,
    error_message: str = "",
) -> bytes:
    escaped_repo = html.escape(repo_name or "decky-sync-vault", quote=True)
    escaped_pin = html.escape(pin, quote=True)
    error_banner = (
        f'<div class="err">{html.escape(error_message)}</div>'
        if error_message
        else ""
    )

    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Decky Sync — Phone Setup</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 20px 16px 40px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0e141b;
      color: #e6edf5;
      line-height: 1.5;
    }}
    .card {{
      max-width: 480px;
      margin: 0 auto;
      background: #17212c;
      border: 1px solid rgba(255,255,255,0.12);
      border-radius: 14px;
      padding: 20px;
      box-shadow: 0 12px 30px rgba(0,0,0,0.45);
    }}
    h1 {{ font-size: 21px; margin: 0 0 6px; }}
    .sub {{ font-size: 13px; color: #9fb3c8; margin-bottom: 18px; }}
    .step {{
      background: rgba(255,255,255,0.04);
      border: 1px solid rgba(255,255,255,0.08);
      border-radius: 10px;
      padding: 14px;
      margin-bottom: 14px;
    }}
    .step-title {{
      font-size: 13px;
      font-weight: 700;
      color: #66c0f4;
      margin-bottom: 6px;
      text-transform: uppercase;
      letter-spacing: 0.4px;
    }}
    .btn {{
      display: block;
      width: 100%;
      padding: 12px 14px;
      border-radius: 8px;
      border: none;
      font-size: 15px;
      font-weight: 700;
      text-align: center;
      text-decoration: none;
      cursor: pointer;
    }}
    .btn-gh {{
      background: #238636;
      color: #ffffff;
      margin-top: 8px;
    }}
    .btn-primary {{
      background: #1a9fff;
      color: #ffffff;
      margin-top: 10px;
    }}
    label {{
      display: block;
      font-size: 13px;
      font-weight: 600;
      margin: 10px 0 4px;
    }}
    input[type="text"], input[type="password"] {{
      width: 100%;
      padding: 11px 12px;
      border-radius: 8px;
      border: 1px solid rgba(255,255,255,0.2);
      background: #0b1016;
      color: #ffffff;
      font-size: 15px;
    }}
    .hint {{ font-size: 12px; color: #9fb3c8; margin-top: 4px; }}
    .err {{
      background: rgba(239, 68, 68, 0.16);
      border: 1px solid rgba(239, 68, 68, 0.5);
      color: #fecaca;
      padding: 10px 12px;
      border-radius: 8px;
      font-size: 13px;
      margin-bottom: 14px;
    }}
    .lock {{
      font-size: 12px;
      color: #86efac;
      margin-top: 12px;
      text-align: center;
    }}
  </style>
</head>
<body>
  <div class="card">
    <h1>Decky Sync Setup</h1>
    <div class="sub">
      Create a GitHub access token on your phone and send it directly to your Steam Deck over your local Wi-Fi.
    </div>

    {error_banner}

    <div class="step">
      <div class="step-title">Step 1 · Generate Token on GitHub</div>
      <div class="hint">
        Opens GitHub with <strong>repo</strong> access pre-selected. Scroll down, tap <strong>Generate token</strong>, then copy it.
      </div>
      <a class="btn btn-gh" href="{GITHUB_NEW_TOKEN_URL}" target="_blank" rel="noopener noreferrer">
        Open GitHub Token Generator
      </a>
    </div>

    <form class="step" method="POST" action="/submit">
      <input type="hidden" name="pin" value="{escaped_pin}" />
      <div class="step-title">Step 2 · Connect Steam Deck Vault</div>

      <label for="token">Paste GitHub Token</label>
      <input id="token" name="token" type="password" autocomplete="off" required placeholder="ghp_..." />

      <label for="repo_name">Private Vault Repository Name</label>
      <input id="repo_name" name="repo_name" type="text" value="{escaped_repo}" required />
      <div class="hint">Decky Sync creates or links this private repository automatically.</div>

      <button class="btn btn-primary" type="submit">
        Connect &amp; Auto-Setup Private Vault
      </button>
    </form>

    <div class="lock">Private repositories only · Token stays on your Steam Deck</div>
  </div>
</body>
</html>"""
    return page.encode("utf-8")


def _render_success_page(*, username: str, repo_full_name: str) -> bytes:
    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Decky Sync — Connected</title>
  <style>
    body {{
      margin: 0;
      padding: 36px 16px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0e141b;
      color: #e6edf5;
      text-align: center;
    }}
    .card {{
      max-width: 440px;
      margin: 0 auto;
      background: #17212c;
      border: 1px solid rgba(74, 222, 128, 0.45);
      border-radius: 14px;
      padding: 26px 20px;
    }}
    h1 {{ color: #4ade80; font-size: 22px; margin: 0 0 10px; }}
    p {{ font-size: 14px; color: #c6d4df; margin: 8px 0; }}
    code {{
      background: rgba(255,255,255,0.08);
      padding: 2px 6px;
      border-radius: 4px;
    }}
  </style>
</head>
<body>
  <div class="card">
    <h1>Steam Deck Connected!</h1>
    <p>Signed in as <strong>{html.escape(username)}</strong></p>
    <p>Private vault linked: <code>{html.escape(repo_full_name)}</code></p>
    <p style="margin-top:16px;color:#9fb3c8;">
      You can close this page and return to your Steam Deck.
    </p>
  </div>
</body>
</html>"""
    return page.encode("utf-8")


class PhoneSetupSession:
    """Short-lived, PIN-protected LAN HTTP server for zero-typing phone onboarding."""

    def __init__(
        self,
        *,
        on_submit: Callable[[str, str], dict[str, Any]],
        default_repo_name: str = "decky-sync-vault",
        bind_host: str = "0.0.0.0",
        advert_host: str = "",
        ttl_seconds: int = 300,
    ) -> None:
        self._on_submit = on_submit
        self._default_repo_name = (default_repo_name or "decky-sync-vault").strip()
        self._bind_host = bind_host
        self._advert_host = advert_host
        self._ttl_seconds = ttl_seconds

        self._pin = secrets.token_urlsafe(18)
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._shutdown_timer: threading.Timer | None = None
        self._expires_at: float = 0.0
        self._port: int = 0
        self._lan_ip: str = ""
        self._status: str = "idle"  # idle | waiting | completed | expired
        self._error: str = ""
        self._username: str = ""
        self._repo_full_name: str = ""

    def start(self) -> dict[str, Any]:
        self.stop()

        session = self
        session._pin = secrets.token_urlsafe(18)
        session._expires_at = time.time() + session._ttl_seconds
        session._status = "waiting"
        session._error = ""
        session._username = ""
        session._repo_full_name = ""

        class SetupHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send(self, code: int, body: bytes, content_type: str = "text/html; charset=utf-8") -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/setup":
                    self._send(404, b"Not Found", "text/plain; charset=utf-8")
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                supplied_pin = (qs.get("pin") or [""])[0]
                if not session._is_valid_pin(supplied_pin):
                    self._send(403, b"Invalid or expired setup PIN.", "text/plain; charset=utf-8")
                    return
                body = _render_setup_page(
                    pin=session._pin,
                    repo_name=session._default_repo_name,
                )
                self._send(200, body)

            def do_POST(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/submit":
                    self._send(404, b"Not Found", "text/plain; charset=utf-8")
                    return
                length = min(65536, max(0, int(self.headers.get("Content-Length", "0") or 0)))
                raw_body = self.rfile.read(length).decode("utf-8", errors="replace")
                form = urllib.parse.parse_qs(raw_body)
                supplied_pin = (form.get("pin") or [""])[0]
                if not session._is_valid_pin(supplied_pin):
                    self._send(403, b"Invalid or expired setup PIN.", "text/plain; charset=utf-8")
                    return

                token = (form.get("token") or [""])[0].strip()
                repo_name = (form.get("repo_name") or [session._default_repo_name])[0].strip() or session._default_repo_name

                result = session._handle_submission(token, repo_name)
                if not result.get("ok"):
                    body = _render_setup_page(
                        pin=session._pin,
                        repo_name=repo_name,
                        error_message=str(result.get("error") or "Setup failed."),
                    )
                    self._send(400, body)
                    return

                body = _render_success_page(
                    username=str(result.get("username") or ""),
                    repo_full_name=str(result.get("repo_full_name") or ""),
                )
                self._send(200, body)
                session._schedule_shutdown(0.6)

        httpd = ThreadingHTTPServer((self._bind_host, 0), SetupHandler)
        httpd.daemon_threads = True
        self._server = httpd
        self._port = int(httpd.server_address[1])
        self._lan_ip = self._advert_host or (
            self._bind_host if self._bind_host != "0.0.0.0" else detect_lan_ip()
        )
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.get_status()

    def _is_valid_pin(self, candidate: str) -> bool:
        if time.time() > self._expires_at:
            with self._lock:
                if self._status == "waiting":
                    self._status = "expired"
            return False
        return bool(candidate) and secrets.compare_digest(candidate, self._pin)

    def _handle_submission(self, token: str, repo_name: str) -> dict[str, Any]:
        result = self._on_submit(token, repo_name)
        with self._lock:
            if result.get("ok"):
                repo = result.get("repo") or {}
                full_name = (
                    f"{repo.get('owner')}/{repo.get('name')}"
                    if repo.get("owner") and repo.get("name")
                    else repo_name
                )
                self._status = "completed"
                self._error = ""
                self._username = str(result.get("username") or "")
                self._repo_full_name = full_name
                return {
                    "ok": True,
                    "username": self._username,
                    "repo_full_name": self._repo_full_name,
                }
            self._error = str(result.get("error") or "Setup failed.")
            return {"ok": False, "error": self._error}

    def _schedule_shutdown(self, delay_sec: float) -> None:
        if self._shutdown_timer:
            self._shutdown_timer.cancel()
        timer = threading.Timer(delay_sec, self._stop_server_only)
        timer.daemon = True
        timer.start()
        self._shutdown_timer = timer

    def _stop_server_only(self) -> None:
        srv = self._server
        self._server = None
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except OSError:
                pass

    def stop(self) -> None:
        if self._shutdown_timer:
            self._shutdown_timer.cancel()
            self._shutdown_timer = None
        self._stop_server_only()
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=1.5)
        self._thread = None

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            remaining = max(0, int(self._expires_at - time.time())) if self._expires_at else 0
            if self._status == "waiting" and remaining == 0:
                self._status = "expired"
                self._schedule_shutdown(0.1)
            active = self._server is not None and self._status == "waiting"
            url = (
                f"http://{self._lan_ip}:{self._port}/setup?pin={urllib.parse.quote(self._pin)}"
                if active and self._port > 0
                else ""
            )
            return {
                "active": active,
                "status": self._status,
                "url": url,
                "lan_ip": self._lan_ip,
                "port": self._port,
                "expires_in": remaining,
                "error": self._error,
                "username": self._username,
                "repo_full_name": self._repo_full_name,
            }
