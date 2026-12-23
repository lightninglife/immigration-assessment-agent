"""Local browser workspace prototype."""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

router = APIRouter(include_in_schema=False)


@router.get("/workspace-ui")
def browser_workspace():
    return FileResponse(
        Path(__file__).parent / "browser_ui" / "index.html",
        media_type="text/html",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/workspace-ui/style.css")
def browser_styles():
    return FileResponse(
        Path(__file__).parent / "browser_ui" / "style.css",
        media_type="text/css",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/workspace-ui/app.js")
def browser_script():
    return FileResponse(
        Path(__file__).parent / "browser_ui" / "app.js",
        media_type="text/javascript",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/workspace-ui/assessments.js")
def browser_assessment_script():
    return FileResponse(
        Path(__file__).parent / "browser_ui" / "assessments.js",
        media_type="text/javascript",
        headers={"Cache-Control": "no-store"},
    )
