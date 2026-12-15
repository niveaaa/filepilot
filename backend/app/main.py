"""FilePilot HTTP API for session-bound uploads, agent requests, and downloads."""

from __future__ import annotations

import asyncio
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles

from backend.app.agent import run_filepilot_request
from backend.app.sessions import SessionRegistry, SessionState
from backend.receiver.storage import _STORE


SESSION_COOKIE = "filepilot_session"
SESSION_TTL = 24 * 60 * 60
MAX_FILE_BYTES = int(os.environ.get("FILEPILOT_MAX_FILE_BYTES", 25 * 1024 * 1024))
MAX_SESSION_FILES = 100
MAX_UPLOAD_BATCH = 10
_SESSIONS = SessionRegistry(SESSION_TTL)
_AGENT_SEMAPHORE = asyncio.Semaphore(4)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10_000)
    file_ids: list[str] | None = Field(default=None, max_length=MAX_SESSION_FILES)


@asynccontextmanager
async def lifespan(_: FastAPI):
    _STORE._cleanup_expired()

    async def cleanup_loop() -> None:
        while True:
            await asyncio.sleep(60 * 60)
            _SESSIONS.purge_expired()
            _STORE._cleanup_expired()

    cleaner = asyncio.create_task(cleanup_loop())
    try:
        yield
    finally:
        cleaner.cancel()
        try:
            await cleaner
        except asyncio.CancelledError:
            pass


app = FastAPI(title="FilePilot", version="0.1.0", lifespan=lifespan)
_FRONTEND_DIST = Path(__file__).parents[2] / "frontend" / "dist"
if (_FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=_FRONTEND_DIST / "assets"), name="assets")


def _get_or_create_session(request: Request, response: Response) -> SessionState:
    session_id = request.cookies.get(SESSION_COOKIE)
    state = _SESSIONS.get(session_id)
    if state is not None:
        return state
    session_id = secrets.token_urlsafe(32)
    state = _SESSIONS.create(session_id)
    response.set_cookie(
        SESSION_COOKIE,
        session_id,
        max_age=SESSION_TTL,
        httponly=True,
        secure=os.environ.get("FILEPILOT_COOKIE_SECURE", "0") == "1",
        samesite="lax",
        path="/",
    )
    return state


def _existing_session(request: Request) -> SessionState:
    state = _SESSIONS.get(request.cookies.get(SESSION_COOKIE))
    if state is None:
        raise HTTPException(status_code=401, detail="Your session expired. Refresh to start a new session.")
    return state


def _safe_file_info(info: dict) -> dict:
    return {
        "file_id": info["file_id"],
        "filename": info["filename"],
        "mime_type": info["mime_type"],
        "size_bytes": info["size_bytes"],
    }


def _response_payload(state: SessionState) -> dict:
    return {
        "files": [_safe_file_info(item) for item in state.uploads.values()],
        "messages": list(state.messages[-100:]),
    }


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/session")
async def get_session(request: Request, response: Response) -> dict:
    state = _get_or_create_session(request, response)
    return _response_payload(state)


@app.delete("/api/chat")
async def clear_chat(request: Request) -> dict:
    state = _existing_session(request)
    state.messages.clear()
    return _response_payload(state)


@app.post("/api/files")
async def upload_files(
    request: Request,
    response: Response,
    files: Annotated[list[UploadFile], File()],
) -> dict:
    state = _get_or_create_session(request, response)
    if not files or len(files) > MAX_UPLOAD_BATCH:
        raise HTTPException(status_code=400, detail=f"Upload between 1 and {MAX_UPLOAD_BATCH} files at a time.")
    if len(state.files) + len(files) > MAX_SESSION_FILES:
        raise HTTPException(status_code=413, detail=f"A session can contain at most {MAX_SESSION_FILES} files.")

    uploaded: list[dict] = []
    try:
        for upload in files:
            chunks: list[bytes] = []
            total = 0
            while chunk := await upload.read(64 * 1024):
                total += len(chunk)
                if total > MAX_FILE_BYTES:
                    raise HTTPException(status_code=413, detail=f"{upload.filename or 'File'} exceeds the upload size limit.")
                chunks.append(chunk)
            try:
                file_id = _STORE._register_input(state.session_id, upload.filename or "", b"".join(chunks))
            except ValueError as error:
                raise HTTPException(status_code=415, detail=str(error)) from error
            info = _STORE._get_metadata(state.session_id, file_id)
            state.files[file_id] = info
            state.uploads[file_id] = info
            uploaded.append(_safe_file_info(info))
    except Exception:
        for info in uploaded:
            # The storage layer expires these temporary records; removing a partial
            # API batch immediately avoids leaving orphaned upload records.
            _STORE._delete(state.session_id, info["file_id"])
            state.files.pop(info["file_id"], None)
            state.uploads.pop(info["file_id"], None)
        raise
    finally:
        for upload in files:
            await upload.close()
    return {"files": uploaded, "session_files": [_safe_file_info(item) for item in state.uploads.values()]}


@app.delete("/api/files/{file_id}")
async def delete_file(file_id: str, request: Request) -> dict:
    state = _existing_session(request)
    if file_id not in state.uploads:
        # DELETE is idempotent: a stale UI or a repeated click may already have
        # removed this upload from the session list.
        return {"files": [_safe_file_info(item) for item in state.uploads.values()]}
    try:
        _STORE._delete(state.session_id, file_id)
    except PermissionError:
        raise HTTPException(status_code=404, detail="Uploaded file not found in this session.") from None
    except FileNotFoundError:
        # Storage may have expired or removed the bytes independently. Clear the
        # stale session reference and let the client refresh its file list.
        pass
    state.uploads.pop(file_id, None)
    state.files.pop(file_id, None)
    return {"files": [_safe_file_info(item) for item in state.uploads.values()]}


@app.post("/api/chat")
async def chat(request: Request, body: ChatRequest) -> dict:
    state = _existing_session(request)
    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Enter a request.")
    if body.file_ids is None:
        selected = list(state.uploads.values())
    else:
        if any(file_id not in state.uploads for file_id in body.file_ids):
            raise HTTPException(status_code=404, detail="A selected file is not in this session.")
        selected = [state.uploads[file_id] for file_id in body.file_ids]

    state.messages.append({"role": "user", "content": message})
    async with _AGENT_SEMAPHORE:
        result = await run_filepilot_request(message, state.session_id, selected)
    for operation in result.operation_results:
        output_id = operation.get("output_file_id")
        if operation.get("success") is True and isinstance(output_id, str):
            try:
                info = _STORE._get_metadata(state.session_id, output_id)
            except (FileNotFoundError, PermissionError):
                continue
            state.files[output_id] = info
    state.messages.append({
        "role": "assistant",
        "content": result.message,
        "status": result.status,
        "operation_results": result.operation_results,
    })
    state.messages[:] = state.messages[-100:]
    return {"status": result.status, "message": result.message,
            "operation_results": result.operation_results, **_response_payload(state)}


def _owned_file(state: SessionState, file_id: str) -> tuple[dict, bytes]:
    if file_id not in state.files:
        raise HTTPException(status_code=404, detail="File not found in this session.")
    try:
        return _STORE._read_input(state.session_id, file_id)
    except (FileNotFoundError, PermissionError):
        raise HTTPException(status_code=404, detail="File not found in this session.") from None


def _disposition(filename: str, kind: str) -> str:
    return f"{kind}; filename*=UTF-8''{quote(filename, safe='')}"


@app.get("/api/files/{file_id}/download")
async def download_file(file_id: str, request: Request) -> Response:
    state = _existing_session(request)
    metadata, content = _owned_file(state, file_id)
    return Response(
        content=content,
        media_type=metadata["mime_type"],
        headers={"Content-Disposition": _disposition(metadata["filename"], "attachment"),
                 "X-Content-Type-Options": "nosniff"},
    )


@app.get("/api/files/{file_id}/preview")
async def preview_file(file_id: str, request: Request) -> Response:
    state = _existing_session(request)
    metadata, content = _owned_file(state, file_id)
    if not metadata["mime_type"].startswith("image/"):
        raise HTTPException(status_code=415, detail="Preview is available for image files only.")
    return Response(content=content, media_type=metadata["mime_type"],
                    headers={"Content-Disposition": _disposition(metadata["filename"], "inline"),
                             "X-Content-Type-Options": "nosniff"})


@app.get("/")
async def frontend_index() -> Response:
    index_path = _FRONTEND_DIST / "index.html"
    if index_path.is_file():
        return FileResponse(index_path)
    return HTMLResponse(
        "<h1>FilePilot API is running</h1><p>Start the frontend with <code>npm run dev</code> in frontend/.</p>"
    )
