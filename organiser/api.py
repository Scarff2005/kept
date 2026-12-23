from __future__ import annotations

from dataclasses import replace

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import PROJECT_ROOT, Settings
from .service import OrganiserService
from .storage import Repository

STATIC_DIR = PROJECT_ROOT / "static"


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    title: str | None = Field(default=None, max_length=80)
    project: str | None = Field(default=None, max_length=60)


class ItemPatch(BaseModel):
    done: bool | None = None
    due_date: str | None = None
    priority: str | None = None
    owner: str | None = None


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)


def create_app(settings: Settings | None = None, db_path: str | None = None, extractor=None) -> FastAPI:
    settings = settings or Settings.from_env()
    if db_path:
        settings = replace(settings, db_path=db_path)
    repo = Repository(settings.db_path)
    service = OrganiserService(repo, settings, extractor=extractor)

    app = FastAPI(title="Kept", version="1.0.0", docs_url="/api/docs", redoc_url=None)
    app.state.service = service

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        file = STATIC_DIR / "index.html"
        if not file.exists():
            raise HTTPException(status_code=500, detail="Frontend files are missing")
        return FileResponse(file)

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon():
        file = STATIC_DIR / "favicon.svg"
        if not file.exists():
            raise HTTPException(status_code=404)
        return FileResponse(file)

    @app.get("/api/health")
    def health():
        return service.health()

    @app.get("/api/stats")
    def stats():
        return service.stats()

    @app.post("/api/notes")
    def add_note(payload: NoteIn):
        try:
            return service.add_note(text=payload.text, title=payload.title, project=payload.project)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/items")
    def list_items(
        status: str = Query(default="open", pattern="^(open|done|all)$"),
        project: str | None = Query(default=None, max_length=60),
        owner: str | None = Query(default=None, max_length=60),
    ):
        return service.list_items(status=status, project=project, owner=owner)

    @app.patch("/api/items/{item_id}")
    def patch_item(item_id: int, payload: ItemPatch):
        changes = payload.model_dump(exclude_unset=True)
        try:
            updated = service.update_item(item_id, changes)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if updated is None:
            raise HTTPException(status_code=404, detail="Action item not found")
        return updated

    @app.delete("/api/items/{item_id}")
    def delete_item(item_id: int):
        if not service.delete_item(item_id):
            raise HTTPException(status_code=404, detail="Action item not found")
        return {"deleted": True, "id": item_id}

    @app.get("/api/plan")
    def plan():
        return service.plan()

    @app.post("/api/ask")
    def ask(payload: AskIn):
        try:
            return service.ask(payload.question)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return app
