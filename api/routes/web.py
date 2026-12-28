"""Serves the built web app (web/, Vite + React) under /app on the API's own origin.

Same origin keeps the strict CSP (`script-src 'self'`), the SameSite=Strict cookies and the
Origin / Idempotency-Key checks working without CORS. Client-side routes (/app/trade, ...)
get index.html. Hashed build assets are cached for a year; everything else is no-store.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response

router = APIRouter(tags=["web"], include_in_schema=False)
REPO = Path(__file__).resolve().parent.parent.parent
MEDIA = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".json": "application/json",
    ".txt": "text/plain",
    ".woff2": "font/woff2",
    ".apk": "application/vnd.android.package-archive",
}


def dist_dir(request: Request) -> Path:
    configured = request.app.state.core.settings.web_dist_dir
    return Path(configured) if configured else REPO / "web" / "dist"


@router.get("/")
async def root() -> RedirectResponse:
    return RedirectResponse("/app/", status_code=307)


@router.get("/ui")  # the first login page, long replaced by the app: old bookmarks still work
@router.get("/app")
async def app_no_slash() -> RedirectResponse:
    return RedirectResponse("/app/", status_code=307)


@router.get("/app/{path:path}", response_model=None)
async def web(path: str, request: Request) -> Response:
    root = dist_dir(request).resolve()
    index = root / "index.html"
    if not index.is_file():
        raise HTTPException(
            503,
            {
                "error": "web_not_built",
                "detail": "build the web app: cd web && npm ci && npm run build",
            },
        )
    target = (root / path).resolve() if path else index
    if root not in target.parents and target != index:
        raise HTTPException(404)
    if target.is_file():
        suffix = target.suffix.lower()
        media = (
            MEDIA.get(suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        )
        headers = {}
        if path.startswith("assets/"):  # content-hashed file names
            headers["Cache-Control"] = "public, max-age=31536000, immutable"
        if target.name == "sw.js":
            headers["Service-Worker-Allowed"] = "/app/"
        return FileResponse(target, media_type=media, headers=headers)
    if "." in Path(path).name:  # a missing file, not a client-side route
        raise HTTPException(404)
    return FileResponse(index, media_type="text/html")
