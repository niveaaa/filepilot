# FilePilot Receiver proof of concept

This is a minimal GraftCode Receiver for Milestone 1. Its sole public tool,
`FileTools.count_words(text: str) -> int`, counts words in supplied text. It
keeps the contract to a static method and primitive arguments/results, as in
the official GraftCode Python MCP quick start.

## Local check

From the repository root, run:

```sh
python -m unittest discover -s backend/receiver/tests -v
```

## Verified Gateway and MCP setup

Verified with Graftcode Gateway 1.5.2 and Python 3.11. On Linux amd64, install
the Gateway archive into a persistent per-user directory (the archive is
about 100 MB):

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

From the repository root, start Gateway and leave its terminal running:

```sh
"$HOME/.local/share/filepilot/gateway-1.5.2/bin/gg" --runtime python \
  --modules ./backend/receiver/ --port 18080 --httpPort 18081
```

Gateway 1.5.2 exposed MCP at `http://localhost:18080/mcp`. The official Codex
CLI can connect to a Streamable HTTP MCP server with:

```sh
codex mcp add filepilot --url http://localhost:18080/mcp
codex mcp list
```

This writes the server entry to the user-level Codex configuration. Restart
Codex after adding it so the tool list refreshes. Alternatively, add this to
`~/.codex/config.toml`:

```toml
[mcp_servers.filepilot]
url = "http://localhost:18080/mcp"
```

With the Gateway running, MCP `tools/list` returned `count_words` with a string
input and integer result. An MCP `tools/call` using `"FilePilot GraftCode MCP
test"` returned `4`. GMA/GSMU were enabled for that discovery run; Gateway
uploaded the callable model to GraftCode. Do not start Gateway with its default
publication behavior unless that upload is acceptable.
