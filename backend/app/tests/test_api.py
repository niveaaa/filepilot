"""HTTP workflow tests that exercise real Receiver file operations."""

from __future__ import annotations

import asyncio
import json

import httpx

from backend.app import main
from backend.app.agent import AgentResponse
from backend.receiver.file_tools import FileTools


def test_upload_format_and_download_output(monkeypatch):
    async def fake_agent(message, session_id, files):
        operation = json.loads(
            FileTools.format_json(session_id, files[0]["file_id"], "pretty.json")
        )
        return AgentResponse("completed", "Formatted the JSON file.", [operation])

    monkeypatch.setattr(main, "run_filepilot_request", fake_agent)

    async def workflow():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            uploaded = await client.post(
                "/api/files",
                files={"files": ("smoke.json", b'{"ok":true}', "application/json")},
            )
            assert uploaded.status_code == 200
            input_id = uploaded.json()["files"][0]["file_id"]

            response = await client.post("/api/chat", json={"message": "Format this JSON"})
            assert response.status_code == 200
            body = response.json()
            assert body["status"] == "completed"
            assert body["operation_results"][0]["success"] is True
            output = body["operation_results"][0]
            assert output["filename"] == "pretty.json"
            assert any(item["file_id"] == input_id for item in body["files"])
            assert body["messages"][-1]["operation_results"] == body["operation_results"]

            download = await client.get(f"/api/files/{output['output_file_id']}/download")
            assert download.status_code == 200
            assert json.loads(download.content) == {"ok": True}
    asyncio.run(workflow())


def test_files_are_private_to_the_session():
    async def workflow():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as owner, \
                httpx.AsyncClient(transport=transport, base_url="http://test") as stranger:
            uploaded = await owner.post(
                "/api/files",
                files={"files": ("private.txt", b"private", "text/plain")},
            )
            file_id = uploaded.json()["files"][0]["file_id"]
            await stranger.get("/api/session")
            response = await stranger.get(f"/api/files/{file_id}/download")
            assert response.status_code == 404
    asyncio.run(workflow())


def test_unsupported_upload_is_rejected():
    async def workflow():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/files",
                files={"files": ("program.exe", b"not allowed", "application/octet-stream")},
            )
            assert response.status_code == 415
    asyncio.run(workflow())


def test_chat_requires_a_live_session():
    async def workflow():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/api/chat", json={"message": "Format this"})
            assert response.status_code == 401
    asyncio.run(workflow())
