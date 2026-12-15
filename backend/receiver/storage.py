"""Private, session-scoped temporary storage for the FilePilot Receiver."""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any


_FILE_ID_PATTERN = re.compile(r"^file_[0-9a-f]{32}$")
_SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_MAX_FILE_BYTES = int(os.environ.get("FILEPILOT_MAX_FILE_BYTES", 25 * 1024 * 1024))
_RETENTION_SECONDS = int(os.environ.get("FILEPILOT_RETENTION_SECONDS", 24 * 60 * 60))
_DEFAULT_ROOT = Path(
    os.environ.get("FILEPILOT_STORAGE_DIR", str(Path(tempfile.gettempdir()) / "filepilot-storage"))
)

_MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".csv": "text/csv",
    ".json": "application/json",
    ".txt": "text/plain",
}


class _FileStore:
    """Store bytes under generated IDs; callers never supply storage paths."""

    def __init__(self, root: Path = _DEFAULT_ROOT) -> None:
        self.root = root
        self._lock = threading.RLock()
        self._active_ids: set[str] = set()

    def _get_metadata(self, session_id: str, file_id: str) -> dict[str, Any]:
        metadata, _ = self._read_input(session_id, file_id)
        return metadata

    def _safe_name(self, filename: str) -> tuple[str, str]:
        if not isinstance(filename, str) or not filename:
            raise ValueError("A filename is required.")
        # Treat both slash styles as separators, regardless of the host OS.
        base = PureWindowsPath(filename).name
        base = PurePosixPath(base).name
        if base in {"", ".", ".."}:
            raise ValueError("The filename is invalid.")
        suffix = Path(base).suffix.lower()
        if suffix not in _MIME_TYPES:
            raise ValueError("Unsupported file type.")
        stem = Path(base).stem.strip(" .")
        if not stem:
            stem = "file"
        stem = re.sub(r"[^\w.-]+", "_", stem, flags=re.UNICODE)[:100]
        return f"{stem}{suffix}", suffix

    def _validate_content(self, suffix: str, content: bytes) -> None:
        if not content:
            raise ValueError("The file is empty.")
        if len(content) > _MAX_FILE_BYTES:
            raise ValueError("The file exceeds the configured size limit.")

        if suffix == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("The file content does not match its PNG extension.")
        if suffix in {".jpg", ".jpeg"} and not content.startswith(b"\xff\xd8\xff"):
            raise ValueError("The file content does not match its JPEG extension.")
        if suffix == ".webp" and not (
            content.startswith(b"RIFF") and content[8:12] == b"WEBP"
        ):
            raise ValueError("The file content does not match its WebP extension.")
        if suffix == ".pdf" and not content.startswith(b"%PDF-"):
            raise ValueError("The file content does not match its PDF extension.")
        if suffix in {".csv", ".json", ".txt"}:
            try:
                content.decode("utf-8-sig")
            except UnicodeDecodeError as error:
                raise ValueError("Text files must use UTF-8 encoding.") from error

    def _validate_session_id(self, session_id: str) -> None:
        if not isinstance(session_id, str) or not _SESSION_ID_PATTERN.fullmatch(session_id):
            raise ValueError("The session ID is invalid.")

    def _metadata_path(self, file_id: str) -> Path:
        if not isinstance(file_id, str) or not _FILE_ID_PATTERN.fullmatch(file_id):
            raise FileNotFoundError("File not found.")
        return self.root / f"{file_id}.json"

    def _data_path(self, file_id: str) -> Path:
        if not isinstance(file_id, str) or not _FILE_ID_PATTERN.fullmatch(file_id):
            raise FileNotFoundError("File not found.")
        return self.root / f"{file_id}.bin"

    def _load_metadata(self, file_id: str) -> dict[str, Any]:
        metadata_path = self._metadata_path(file_id)
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise FileNotFoundError("File not found.") from error
        return metadata

    def _register_input(self, session_id: str, filename: str, content: bytes) -> str:
        """Trusted upload/backend entry point; deliberately not MCP-public."""
        self._validate_session_id(session_id)
        safe_name, suffix = self._safe_name(filename)
        self._validate_content(suffix, content)
        return self._write(session_id, safe_name, suffix, content)

    def _write_output(self, session_id: str, filename: str, content: bytes) -> str:
        self._validate_session_id(session_id)
        safe_name, suffix = self._safe_name(filename)
        self._validate_content(suffix, content)
        return self._write(session_id, safe_name, suffix, content)

    def _delete(self, session_id: str, file_id: str) -> None:
        """Delete one owned temporary file, used to roll back failed uploads."""
        self._validate_session_id(session_id)
        with self._lock:
            metadata = self._load_metadata(file_id)
            if not secrets.compare_digest(metadata.get("session_id", ""), session_id):
                raise PermissionError("File is not available in this session.")
            self._data_path(file_id).unlink(missing_ok=True)
            self._metadata_path(file_id).unlink(missing_ok=True)

    def _write(self, session_id: str, filename: str, suffix: str, content: bytes) -> str:
        file_id = f"file_{secrets.token_hex(16)}"
        metadata = {
            "file_id": file_id,
            "session_id": session_id,
            "filename": filename,
            "extension": suffix,
            "mime_type": _MIME_TYPES[suffix],
            "size_bytes": len(content),
            "created_at": time.time(),
        }
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        data_path = self._data_path(file_id)
        metadata_path = self._metadata_path(file_id)
        with self._lock:
            data_path.write_bytes(content)
            metadata_path.write_text(
                json.dumps(metadata, separators=(",", ":")), encoding="utf-8"
            )
        return file_id

    def _read_input(self, session_id: str, file_id: str) -> tuple[dict[str, Any], bytes]:
        self._validate_session_id(session_id)
        with self._lock:
            metadata = self._load_metadata(file_id)
            if not secrets.compare_digest(metadata.get("session_id", ""), session_id):
                raise PermissionError("File is not available in this session.")
            self._active_ids.add(file_id)
            try:
                content = self._data_path(file_id).read_bytes()
            except OSError as error:
                raise FileNotFoundError("File not found.") from error
            finally:
                self._active_ids.discard(file_id)
        return metadata, content

    def _cleanup_expired(self, max_age_seconds: int = _RETENTION_SECONDS) -> int:
        """Idempotently remove expired entries, skipping active file IDs."""
        if max_age_seconds < 0:
            raise ValueError("Retention age must not be negative.")
        cutoff = time.time() - max_age_seconds
        removed = 0
        with self._lock:
            if not self.root.exists():
                return 0
            for metadata_path in self.root.glob("file_*.json"):
                file_id = metadata_path.stem
                if not _FILE_ID_PATTERN.fullmatch(file_id) or file_id in self._active_ids:
                    continue
                try:
                    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                    if float(metadata.get("created_at", 0)) >= cutoff:
                        continue
                    self._data_path(file_id).unlink(missing_ok=True)
                    metadata_path.unlink(missing_ok=True)
                    removed += 1
                except (OSError, ValueError, json.JSONDecodeError):
                    # A later cleanup can safely retry malformed or busy entries.
                    continue
        return removed


_STORE = _FileStore()
