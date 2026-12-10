"""/ui: a minimal page to log in and register passkeys until the PWA arrives (Phase 5)."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

router = APIRouter(tags=["ui"], include_in_schema=False)
STATIC = Path(__file__).resolve().parent.parent / "static"


@router.get("/ui")
async def page() -> FileResponse:
    return FileResponse(STATIC / "index.html", media_type="text/html")


@router.get("/ui/app.js")
async def script() -> FileResponse:
    return FileResponse(STATIC / "app.js", media_type="text/javascript")


@router.get("/ui/app.css")
async def style() -> FileResponse:
    return FileResponse(STATIC / "app.css", media_type="text/css")


@router.get("/ui/sw.js")
async def service_worker() -> FileResponse:
    return FileResponse(
        STATIC / "sw.js", media_type="text/javascript", headers={"Service-Worker-Allowed": "/ui"}
    )
