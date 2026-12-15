# FilePilot

FilePilot is an AI-powered file utility built for **Build with GraftCode — Track 1: AI Agents & MCP (PS11)**. Describe a file task in plain language; a Gemini agent selects and invokes file-processing methods exposed by the GraftCode Gateway over MCP.

## Demo video

https://github.com/user-attachments/assets/b7e15dee-dd77-4624-bcdc-9a226b163954

## What it does

Upload and select files, describe an operation in the chat, and download the processed result. FilePilot supports:

- **Images:** inspect metadata, convert PNG/JPEG/WebP, compress, and resize.
- **PDFs:** merge, split by page range, and extract embedded text.
- **Data:** convert CSV to JSON, JSON to CSV, and pretty-print JSON.
- **Chat workflow:** ask for missing details, chain supported operations, and report success only after a successful Receiver result is confirmed.

Supported upload types are PNG, JPG/JPEG, WebP, PDF, CSV, JSON, and UTF-8 TXT. PDF text extraction reads embedded text; it does not OCR scanned pages.

## Architecture

```mermaid
flowchart TB
  U[User] --> FE[React + TypeScript frontend]
  FE -->|HTTP: upload, chat, results| API[FastAPI application]
  API -->|session ID + safe file metadata| AG[Gemini agent<br/>OpenAI Agents SDK]
  AG -->|Streamable HTTP MCP| GW[GraftCode Gateway]
  GW -->|exposed Python methods| R[FileTools Receiver]
  API --> S[(Temporary file storage)]
  R --> S
  FE -.->|download / image preview| API
```

### Why GraftCode is central

The file-processing implementation lives in the Python `FileTools` Receiver at `backend/receiver/file_tools.py`. GraftCode Gateway exposes those methods as MCP tools. The agent connects to the Gateway's Streamable HTTP MCP endpoint, discovers the exposed tools, and invokes them based on the request. The agent does not call a parallel set of hand-written file-operation endpoints; the FastAPI routes handle application concerns such as uploads, sessions, chat, previews, and downloads, while the Receiver does the file processing.

Receiver methods use narrow arguments such as `session_id`, opaque `file_id` values, and operation options. Processing methods return JSON-encoded result strings containing a success flag and safe output metadata. The application checks those results before showing a successful completion.

## Components and technologies

| Component | Technology | Responsibility |
| --- | --- | --- |
| Web app | React, TypeScript, Vite | Upload/select files, chat, display results, preview images, and download outputs |
| Application API | Python, FastAPI, Uvicorn | Browser sessions, upload validation, chat orchestration, file access, and cleanup scheduling |
| Agent | OpenAI Agents SDK with Gemini | Understand requests, choose tools, ask clarifying questions, and confirm results |
| Model API | Gemini OpenAI-compatible Chat Completions endpoint | Language understanding and tool selection |
| MCP integration | GraftCode Gateway and generated MCP exposure | Discover and invoke the Receiver's Python methods |
| Receiver | Python, Pillow, pypdf, standard library | Image, PDF, CSV, and JSON operations |
| Storage | Private local temporary directory | Store uploads and generated outputs under unpredictable file IDs |

## GraftCode and MCP setup

The working setup was verified with **GraftCode Gateway 1.5.2** on Linux amd64 and Python 3.11. The Gateway loads the Receiver directory and serves MCP locally at `http://localhost:18080/mcp` (its Vision interface is on port 18080; its HTTP port is 18081).

Install the verified Linux amd64 release once:

```sh
gateway_dir="$HOME/.local/share/filepilot/gateway-1.5.2"
mkdir -p "$gateway_dir"
curl -fL https://github.com/grft-dev/graftcode-gateway/releases/download/v1.5.2/gg_linux_amd64.tar.gz \
  -o "$gateway_dir/gg_linux_amd64.tar.gz"
(
  cd "$gateway_dir"
  printf '%s  %s\n' 'd3d7be689657179dae535367defe29070cdfb2d6dd5d70bb58fa792cac0c1cec' 'gg_linux_amd64.tar.gz' \
    | sha256sum -c -
  tar -xzf gg_linux_amd64.tar.gz
)
```

Then, from the repository root, start it in its own terminal:

```sh
PYTHONPATH="$PWD/.venv311/lib/python3.11/site-packages${PYTHONPATH:+:$PYTHONPATH}" \
  "$HOME/.local/share/filepilot/gateway-1.5.2/bin/gg" --runtime python \
  --modules ./backend/receiver/ --port 18080 --httpPort 18081
```

Keep Gateway running while using FilePilot. The `PYTHONPATH` makes the project's Pillow and pypdf dependencies available to the Gateway's Python runtime. On Gateway startup, GraftCode may upload the callable model to its service as part of its normal setup.

The Receiver includes `count_words`, used as the minimal Milestone 1 proof of concept, plus the file-processing methods below. The browser agent is allowlisted to use the ten file-operation methods:

`inspect_image`, `convert_image`, `compress_image`, `resize_image`, `merge_pdfs`, `split_pdf`, `extract_pdf_text`, `csv_to_json`, `json_to_csv`, and `format_json`.

To optionally make the local Gateway available as a tool server to Codex itself, configure:

```toml
[mcp_servers.filepilot]
url = "http://localhost:18080/mcp"
```

This Codex configuration is optional for the FilePilot browser app. The browser app's agent connects to the endpoint configured by `FILEPILOT_MCP_URL`. The [Receiver setup guide](backend/receiver/README.md) has additional Gateway and MCP verification notes.

## Quick start

### Prerequisites

- Python 3.11
- Node.js and npm compatible with the Vite version in `frontend/package.json`
- GraftCode Gateway 1.5.2 installed as described above
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey)

### Install dependencies

From the repository root:

```sh
python3.11 -m venv .venv311
.venv311/bin/python -m pip install "Pillow>=10,<14" "pypdf>=5,<8"
.venv311/bin/python -m pip install -e 'backend/app[test]'
npm ci --prefix frontend
cp .env.example .env
```

Set your Gemini key in `.env` as `GEMINI_API_KEY`. Keep `.env` local and do not commit it. The agent uses Google's documented [OpenAI compatibility endpoint](https://ai.google.dev/gemini-api/docs/openai) through the Agents SDK's Chat Completions model integration.

### Run the application

Run each component in a separate terminal from the repository root.

**1. GraftCode Gateway:** use the command in [GraftCode and MCP setup](#graftcode-and-mcp-setup).

**2. FastAPI application:**

```sh
set -a
. ./.env
set +a
FILEPILOT_COOKIE_SECURE=0 .venv311/bin/uvicorn backend.app.main:app \
  --host 127.0.0.1 --port 8000
```

`FILEPILOT_COOKIE_SECURE=0` is for local HTTP development. Use secure cookies when serving the app over HTTPS.

**3. Vite frontend:**

```sh
npm run dev --prefix frontend
```

Open the local URL printed by Vite. Its `/api` requests are proxied to `127.0.0.1:8000`. For a production-style local preview, build the frontend and serve it through FastAPI:

```sh
npm run build --prefix frontend
```

Then open `http://127.0.0.1:8000/` while the API is running.

### Environment variables

| Variable | Purpose | Default |
| --- | --- | --- |
| `GEMINI_API_KEY` | Gemini API key used by the agent | Required |
| `FILEPILOT_MODEL` | Gemini model name | `gemini-3.5-flash-lite` |
| `FILEPILOT_MCP_URL` | GraftCode Streamable HTTP endpoint | `http://localhost:18080/mcp` |
| `FILEPILOT_STORAGE_DIR` | Temporary source/output file directory | System temp directory + `/filepilot-storage` (normally `/tmp/filepilot-storage`) |
| `FILEPILOT_MAX_FILE_BYTES` | Maximum size for one uploaded/processed file | 25 MiB |
| `FILEPILOT_RETENTION_SECONDS` | File retention period | 86400 seconds (24 hours) |
| `FILEPILOT_COOKIE_SECURE` | Require HTTPS for the session cookie | `0`; set to `1` when serving over HTTPS |

The API and Gateway/Receiver must use the same storage directory and have access to the same local files. The default local configuration uses `/tmp/filepilot-storage` for both.

## Application API

The frontend uses these application routes. They are not substitutes for the Receiver's MCP file-operation tools; they manage the browser workflow around those tools.

| Method and path | Purpose |
| --- | --- |
| `GET /api/health` | Readiness check |
| `GET /api/session` | Get or create the browser session and return its files/messages |
| `POST /api/files` | Upload 1–10 files in one request |
| `DELETE /api/files/{file_id}` | Delete an uploaded file from the active session and temporary storage |
| `POST /api/chat` | Send a natural-language request and selected file IDs to the agent |
| `DELETE /api/chat` | Clear the current session's chat history |
| `GET /api/files/{file_id}/download` | Download an uploaded or generated file belonging to the session |
| `GET /api/files/{file_id}/preview` | Preview a session-owned image |

Each chat request has the form `{"message":"Format this JSON","file_ids":["file_…"]}`. The API returns an assistant status, message, operation results, the session's uploaded-file list, and chat history. Generated outputs are downloadable from result cards but are kept out of the uploaded-file list.

## File handling and safety

- Uploads and outputs use unpredictable `file_…` identifiers; local paths are never sent to the model or accepted from it.
- File names are normalized, extensions are allowlisted, and PNG/JPEG/WebP/PDF signatures are checked. Text formats must decode as UTF-8.
- The default file limit is 25 MiB; an upload batch can contain at most 10 files and a session can contain at most 100.
- Each file record is bound to a random browser session ID. Receiver operations check that the file belongs to the supplied session.
- The agent receives the session ID and safe file metadata, not the uploaded bytes. A tool-input guardrail binds calls to the active session, and only the allowlisted file tools are exposed to the agent.
- The agent accepts a completed operation only when each invoked file tool returns a readable result with `success=true`.
- Temporary files are cleaned on API startup and by an hourly cleanup task after the configured 24-hour retention period. Cleanup skips files currently in use within that process.
- Unsupported formats and malformed image/PDF/JSON input return operation failures rather than a claimed success.

## Testing and build checks

Run the Receiver unit tests, agent tests, API tests, and frontend TypeScript/Vite build with:

```sh
.venv311/bin/python -m unittest discover -s backend/receiver/tests -v
.venv311/bin/python -m unittest discover -s backend/app/tests -v
.venv311/bin/python -m pytest backend/app/tests backend/receiver/tests -q
npm run build --prefix frontend
```

The Receiver suite covers image operations, PDF merge/split/text extraction, CSV/JSON conversion, unsupported and missing inputs, session isolation, and cleanup. Agent tests cover MCP result parsing, session binding, operation confirmation, failure handling, and orchestration. API tests cover upload/processing/download behavior, session privacy, unsupported uploads, and expired sessions.

## Current limitations

- Browser session metadata and chat history are held in memory. Restarting the API clears sessions and chat history; users may need to upload files again. This MVP is designed for a single local API process, not a horizontally scaled deployment.
- The local Gateway and application share a filesystem for temporary files. A remote or multi-host deployment needs shared, access-controlled storage or a separate file service.
- The browser session cookie provides session continuity, not full user authentication or account management.
- PDF text extraction reads embedded text only and does not perform OCR.

## Repository layout

```text
filepilot/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI routes and app startup
│   │   ├── sessions.py             # In-memory browser session registry
│   │   ├── agent.py                # Gemini agent and GraftCode MCP client
│   │   ├── pyproject.toml          # API/agent dependencies and test extras
│   │   └── tests/
│   │       ├── test_agent.py       # Agent and MCP workflow tests
│   │       └── test_api.py         # HTTP workflow tests
│   └── receiver/
│       ├── file_tools.py           # GraftCode-exposed file operations
│       ├── storage.py              # Session-scoped temporary file store
│       ├── pyproject.toml          # Receiver dependencies
│       ├── README.md               # Gateway setup and Receiver notes
│       └── tests/
│           └── test_file_tools.py  # Image, PDF, data, and storage tests
├── frontend/
│   ├── src/
│   │   ├── App.tsx                 # Upload, file list, chat, and results UI
│   │   ├── main.tsx                # React entry point
│   │   └── styles.css              # Responsive interface styles
│   ├── index.html
│   ├── package.json
│   ├── package-lock.json
│   ├── tsconfig.json
│   └── vite.config.ts              # Vite config and API proxy
├── .codex/config.toml              # Optional project MCP configuration
├── .env.example                    # Placeholder environment settings
├── .gitignore
├── FilePilot_Codex_Technical_Spec.md
└── README.md
```

## Project specification

Gateway installation checksums, detailed Receiver setup, and MCP verification notes are in [backend/receiver/README.md](backend/receiver/README.md).
