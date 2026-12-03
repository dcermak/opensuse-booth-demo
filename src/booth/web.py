"""Loopback HTTP server, Jinja2 static HTML pre-rendering, and booth JSON API."""

from __future__ import annotations

import json
import mimetypes
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape

from booth.config import BoothConfig
from booth.vm import NoActiveVmError, UnknownFlavorError, VmBusyError, VmManager

DEFAULT_HOST = "127.0.0.2"
DEFAULT_PORT = 8080

_PACKAGE_DIR = Path(__file__).resolve().parent
_TEMPLATES_DIR = _PACKAGE_DIR / "templates"
_STATIC_DIR = _PACKAGE_DIR / "static"

_EXTRA_MIME_TYPES = {
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def _guess_content_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _EXTRA_MIME_TYPES:
        return _EXTRA_MIME_TYPES[ext]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


@dataclass(frozen=True)
class AssetMaps:
    """Explicit URL mappings for configured distro icons and flavor screenshots."""

    configured_files: dict[str, Path]
    """Relative ``/static/`` subpaths mapped to validated on-disk asset files."""
    distro_icon_urls: dict[str, str]
    """Distro ``id`` mapped to its served ``/static/distros/...`` URL."""
    flavor_screenshot_urls: dict[str, str]
    """Flavor ``id`` mapped to its served ``/static/screenshots/...`` URL."""


def _build_asset_maps(config: BoothConfig) -> AssetMaps:
    """Map configured distro icons and screenshots to explicit /static/ URLs."""
    configured_files: dict[str, Path] = {}
    distro_icon_urls: dict[str, str] = {}
    flavor_screenshot_urls: dict[str, str] = {}

    for distro in config.distros:
        rel = f"distros/{distro.id}{distro.icon.suffix.lower()}"
        configured_files[rel] = distro.icon
        distro_icon_urls[distro.id] = f"/static/{rel}"
        for flavor in distro.flavors:
            s_rel = f"screenshots/{flavor.id}{flavor.screenshot.suffix.lower()}"
            configured_files[s_rel] = flavor.screenshot
            flavor_screenshot_urls[flavor.id] = f"/static/{s_rel}"

    return AssetMaps(
        configured_files=configured_files,
        distro_icon_urls=distro_icon_urls,
        flavor_screenshot_urls=flavor_screenshot_urls,
    )


def render_index_html(config: BoothConfig, assets: AssetMaps) -> bytes:
    """Pre-render the kiosk HTML page once from validated config."""
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
    )
    template = env.get_template("index.html.j2")

    distros_payload: list[dict[str, Any]] = []
    for distro in config.distros:
        distros_payload.append(
            {
                "id": distro.id,
                "name": distro.name,
                "subtitle": distro.subtitle,
                "icon_url": assets.distro_icon_urls[distro.id],
                "flavors": [
                    {
                        "id": flavor.id,
                        "name": flavor.name,
                        "display_name": config.flavor_display_name(flavor.id),
                        "screenshot_url": assets.flavor_screenshot_urls[flavor.id],
                        "bullets": list(flavor.bullets),
                    }
                    for flavor in distro.flavors
                ],
            }
        )

    html = template.render(distros=distros_payload)
    return html.encode("utf-8")


class BoothHTTPServer(ThreadingHTTPServer):
    """Loopback ThreadingHTTPServer holding pre-rendered HTML and asset mappings."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        config: BoothConfig,
        vm_manager: VmManager,
        *,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        static_dir: Path = _STATIC_DIR,
    ) -> None:
        self.vm_manager = vm_manager
        self.static_dir = static_dir.resolve()
        assets = _build_asset_maps(config)
        self.configured_files = assets.configured_files
        self.index_html = render_index_html(config, assets)
        super().__init__((host, port), BoothRequestHandler)


class BoothRequestHandler(BaseHTTPRequestHandler):
    server: BoothHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress noisy per-poll access logs; errors still surface via stderr.
        return

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        no_store: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if no_store:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self._send_bytes(status, body, "application/json", no_store=True)

    def _resolve_static(self, rel_path: str) -> Path | None:
        clean = unquote(rel_path).lstrip("/")
        if not clean:
            return None
        if clean in self.server.configured_files:
            return self.server.configured_files[clean]
        candidate = (self.server.static_dir / clean).resolve()
        if (
            not candidate.is_relative_to(self.server.static_dir)
            or not candidate.is_file()
        ):
            return None
        return candidate

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/":
            self._send_bytes(
                HTTPStatus.OK,
                self.server.index_html,
                "text/html; charset=utf-8",
            )
            return

        if path == "/api/status":
            self._send_json(HTTPStatus.OK, self.server.vm_manager.status())
            return

        if path.startswith("/static/"):
            file_path = self._resolve_static(path.removeprefix("/static/"))
            if file_path is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            self._send_bytes(
                HTTPStatus.OK,
                file_path.read_bytes(),
                _guess_content_type(file_path),
            )
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path.startswith("/api/launch/"):
            flavor_id = unquote(path.removeprefix("/api/launch/"))
            if not flavor_id or "/" in flavor_id:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "unknown flavor"})
                return
            try:
                status = self.server.vm_manager.launch(flavor_id)
            except UnknownFlavorError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "unknown flavor"})
                return
            except VmBusyError:
                self._send_json(HTTPStatus.CONFLICT, {"error": "busy"})
                return
            self._send_json(HTTPStatus.OK, status)
            return

        if path == "/api/reset":
            try:
                status = self.server.vm_manager.reset()
            except (VmBusyError, NoActiveVmError) as exc:
                self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
                return
            self._send_json(HTTPStatus.OK, status)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
