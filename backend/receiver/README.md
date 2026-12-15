# FilePilot Receiver

Milestone 2 adds session-scoped image, PDF, and tabular-data operations. The
MCP surface is `FileTools` in `file_tools.py`; stored files are addressed by
random `file_…` IDs, never by local paths. All operations that read files take
the caller's session ID and reject files registered to a different session.
The application backend registers uploads through a private storage entry point
and keeps file IDs attached to an HttpOnly browser session. File operations
remain in the Receiver.

Supported inputs are PNG, JPEG, WebP, PDF, CSV, JSON, and UTF-8 text. The
storage layer validates file extensions and binary signatures, limits files
to 25 MiB by default, stores them under a private temporary directory, and
cleans expired records after 24 hours. Configure these values with
`FILEPILOT_MAX_FILE_BYTES`, `FILEPILOT_RETENTION_SECONDS`, and
`FILEPILOT_STORAGE_DIR`. Do not place secrets or unrelated files in that
directory.

## Local environment and checks

Use Python 3.11 for Gateway compatibility. Dependencies are declared in
`pyproject.toml`; install them into a project-local environment and run the
Milestone 2 unit suite:

```sh
python3.11 -m venv .venv311
.venv311/bin/python -m pip install "Pillow>=10,<14" "pypdf>=5,<8"
.venv311/bin/python -m unittest discover -s backend/receiver/tests -v
```

The suite covers word counting, image inspection/conversion/compression/
resize, PDF merge order/splitting/text extraction, CSV/JSON conversion,
unsupported inputs, missing IDs, session isolation, and idempotent cleanup.

## Verified Gateway and MCP setup

Verified with Graftcode Gateway 1.5.2. On Linux amd64, install the Gateway
archive into a persistent per-user directory (the archive is about 100 MB):

```sh
gateway_dir="$HOME/.local/share/filepilot/gateway-1.5.2"
mkdir -p "$gateway_dir"
curl -fL \
  https://github.com/grft-dev/graftcode-gateway/releases/download/v1.5.2/gg_linux_amd64.tar.gz \
  -o "$gateway_dir/gg_linux_amd64.tar.gz"
(
  cd "$gateway_dir"
  printf '%s  %s\n' \
    'd3d7be689657179dae535367defe29070cdfb2d6dd5d70bb58fa792cac0c1cec' \
    'gg_linux_amd64.tar.gz' | sha256sum -c -
  tar -xzf gg_linux_amd64.tar.gz
)
```

Start Gateway from the repository root and leave its terminal running:

```sh
PYTHONPATH="$PWD/.venv311/lib/python3.11/site-packages${PYTHONPATH:+:$PYTHONPATH}" \
  "$HOME/.local/share/filepilot/gateway-1.5.2/bin/gg" --runtime python \
  --modules ./backend/receiver/ --port 18080 --httpPort 18081
```

The `PYTHONPATH` setting makes dependencies in the project-local Python 3.11
environment available to Gateway's embedded Python runtime and GMA analyzer.
Operation methods return a JSON-encoded string because GraftCode MCP supports
primitive results but does not serialize the Receiver's custom result class.

GMA and GSMU are enabled by default; Gateway may upload the callable model to
GraftCode when it starts. Codex connects to the Streamable HTTP MCP endpoint
at `http://localhost:18080/mcp`:

```sh
codex mcp add filepilot --url http://localhost:18080/mcp
codex mcp list
```

This writes the server entry to user-level Codex configuration. Restart
Codex after adding it so its tool list refreshes. Alternatively, put this in
`~/.codex/config.toml`:

```toml
[mcp_servers.filepilot]
url = "http://localhost:18080/mcp"
```

Milestone 1's `count_words` tool and Milestone 2's 10 local tests have passed.
After starting Gateway with the Python 3.11 dependency path, MCP discovery
listed 11 tools, including the image, PDF, and data operations. A live
`inspect_image` MCP call returned the PNG's format, 13 × 7 dimensions, and
RGB mode. File upload/registration still belongs to the upcoming backend;
the invocation check registered a temporary test image through the private
storage entry point.

## Milestone 3 agent workflow

`backend/app/agent.py` connects the OpenAI Agents SDK to Google's Gemini API
through its OpenAI-compatible Chat Completions endpoint, and to the local
GraftCode Streamable HTTP MCP server. It supplies only the active session ID and safe
file metadata to the model, exposes the ten file operations, and lets the
agent choose or chain them. The model and provider endpoint are configured
with `FILEPILOT_MODEL` and `GEMINI_API_KEY`; the Receiver endpoint can be
changed with `FILEPILOT_MCP_URL`. The default model is `gemini-3.5-flash-lite`.
Copy
`.env.example` to `.env` and load its values through your local environment
manager before launching the host. The agent reads process environment
variables and does not load dotenv files itself. Never commit `.env`.

The Gemini client uses Google's documented OpenAI-compatible endpoint
`https://generativelanguage.googleapis.com/v1beta/openai/` and the Agents SDK's
Chat Completions model path. Create a key in Google AI Studio and set it as
`GEMINI_API_KEY` locally. See [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai)
and [Agents SDK model providers](https://openai.github.io/openai-agents-python/models/).

The app treats the model's final status as untrusted. A `completed` response
is accepted only when every invoked file operation has a parseable MCP result
with `success=true`; missing or failed tool results force a failed response.
An MCP input guardrail binds every tool call to the application's active
session. The model receives IDs and metadata, not the bytes of uploaded files.

The agent flow can be called from the future application backend:

```python
import asyncio
from backend.app.agent import run_filepilot_request

reply = asyncio.run(run_filepilot_request(
    "Convert photo.png to WebP",
    session_id="session_generated_by_the_application",
    files=[{
        "file_id": "file_0123456789abcdef0123456789abcdef",
        "filename": "photo.png",
        "mime_type": "image/png",
        "size_bytes": 12345,
    }],
))
print(reply.status, reply.message)
```

Install the agent dependency into the same project-local Python 3.11
environment and run both milestone suites:

```sh
.venv311/bin/python -m pip install "openai-agents>=0.27,<0.28"
.venv311/bin/python -m unittest discover -s backend/app/tests -v
.venv311/bin/python -m unittest discover -s backend/receiver/tests -v
```

The 10 agent tests cover context minimization, MCP result parsing, tool-result
confirmation, session binding, chained-operation failures, clarification
handling, and runner wiring. This environment has no `OPENAI_API_KEY` or `FILEPILOT_MODEL`,
so a live Gemini run remains to be verified after configuring the key.

## Milestone 4 application

Install the app and test dependencies in the project virtual environment:

```sh
.venv311/bin/python -m pip install -e 'backend/app[test]'
npm install --prefix frontend
```

Start the local GraftCode Gateway as described above. In a second terminal,
load `.env` into the shell and start the API:

```sh
set -a
. ./.env
set +a
FILEPILOT_COOKIE_SECURE=0 .venv311/bin/uvicorn backend.app.main:app \
  --host 127.0.0.1 --port 8000
```

In another terminal, start the React development server:

```sh
npm run dev --prefix frontend
```

Open the local URL printed by Vite. For a production-style local preview, run
`npm run build --prefix frontend` and serve the app through Uvicorn; the API
serves the built frontend at `/`. The development server proxies `/api` to the
backend. `FILEPILOT_COOKIE_SECURE=0` is for local HTTP only; use secure cookies
behind HTTPS in deployment.

The API uses a 24-hour in-memory browser session, limits uploads to 25 MiB per
file and 10 files per request, and exposes `/api/health` for readiness checks.
Run all current Python suites with:

```sh
.venv311/bin/python -m pytest backend/app/tests backend/receiver/tests -q
```
