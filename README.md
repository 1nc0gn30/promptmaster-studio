<h1 align="center">PromptMaster Studio</h1>

<p align="center">Local prompt linter, meta-optimizer, verifier, and MCP server using the Python 3.9+ standard library.</p>

<p align="center">
<a href="https://github.com/1nc0gn30/promptmaster-studio/actions/workflows/ci.yml"><img src="https://github.com/1nc0gn30/promptmaster-studio/actions/workflows/ci.yml/badge.svg?style=flat-square" alt="CI" /></a>
<a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.9%2B-blue?style=flat-square" alt="Python 3.9+" /></a>
<a href="https://opensource.org/licenses/MIT"><img src="https://img.shields.io/badge/License-MIT-yellow?style=flat-square" alt="MIT" /></a>
<a href="pyproject.toml"><img src="https://img.shields.io/badge/dependencies-0-success?style=flat-square" alt="dependencies: 0" /></a>
</p>

| Runtime | Dependencies | Interfaces | Tests |
| --- | --- | --- | --- |
| Python 3.9+ (`pyproject.toml`) | None (`dependencies = []`) | CLI · Web UI · MCP stdio | `pytest tests/` (21 files) |

## 30-Second Quickstart

```bash
git clone https://github.com/1nc0gn30/promptmaster-studio.git
cd promptmaster-studio
python3 -m pip install -e ".[dev]"
promptmaster lint "Summarize this document if possible."
promptmaster serve --host 127.0.0.1 --port 8765
```

Open `http://127.0.0.1:8765`. Defaults are per file: `cli.py` serves on `127.0.0.1:8765`; `server.py` and `bin/promptmaster.js` default to `8123`; `ui_server.start_server` defaults to `127.0.0.1:8000`.

```mermaid
flowchart LR
    CLI["promptmaster CLI\n(src/promptmaster_studio/cli.py)"] --> ENG["Engine\n(src/promptmaster_studio/engine/)"]
    UI["Browser Studio\n(public/index.html)"] --> API["ui_server\n(src/promptmaster_studio/ui_server.py)"]
    API --> ENG
    MCP["MCP stdio server\n(src/promptmaster_studio/mcp_server.py)"] --> ENG
    ENG --> OUT["lint · optimize · tokens · redteam · cove · debate · diff"]
```

## CLI & API

`promptmaster --help` lists all 23 parser entries. Binary entry points: `promptmaster`, `promptmaster-studio` (`pyproject.toml`); also `python3 -m promptmaster_studio.cli` and `node bin/promptmaster.js`.

| Type | Command / Route | Source |
| ---- | --------------- | ------ |
| CLI | `promptmaster lint "<prompt>"` | `cli.py: lint` |
| CLI | `promptmaster optimize "<prompt>" --target anthropic` | `cli.py: optimize` |
| CLI | `promptmaster tokens "<prompt>" --model claude` | `cli.py: tokens` |
| CLI | `promptmaster render "<template>" --var k=v` | `cli.py: render` |
| CLI | `promptmaster redteam \| cove \| debate "<prompt>"` | `cli.py: redteam/cove/debate` |
| CLI | `promptmaster diff \| history \| context \| migrate` | `cli.py: diff/history/context/migrate` |
| CLI | `promptmaster batch \| score \| export` | `cli.py: batch/score/export` |
| CLI | `promptmaster templates \| curriculum` | `cli.py: templates/curriculum` |
| CLI | `promptmaster serve --host 127.0.0.1 --port 8765` | `cli.py: serve (default 8765)` |
| CLI | `promptmaster mcp` / `python3 -m promptmaster_studio.mcp_server` | `mcp_server.py` (12 tools, stdio) |
| CLI | `promptmaster test` / `pytest tests/` | `cli.py: test`, `package.json: test` |
| CLI | `promptmaster stats` (= `platform`, `doctor`, `diagnostics`) | `cli.py: diag aliases` |
| API | `GET /api/health`, `GET /api/stats`, `GET /api/models` | `ui_server.py: do_GET` |
| API | `GET /api/templates`, `GET /api/curriculum` (+ `/<id>`) | `ui_server.py: do_GET` |
| API | `POST /api/optimize`, `/api/lint`, `/api/autofix` | `ui_server.py: do_POST` |
| API | `POST /api/render`, `/api/tokens`, `/api/redteam` | `ui_server.py: do_POST` |
| API | `POST /api/cove`, `/api/debate`, `/api/diff`, `/api/history` | `ui_server.py: do_POST` |

Other launch paths: `python3 server.py --host 127.0.0.1 --port 8123`, `npm start` (`ui_server --port 8123`), `npm run serve` (`http.server 8123 --directory public`), `node bin/promptmaster.js web` (port `8123`), `electron .` (`package.json`).

<details>
<summary>Repository layout</summary>

```
.
├── bin/promptmaster.js        # node launcher (web/desktop/CLI passthrough)
├── server.py                  # python launcher (ui_server, default 8123)
├── src/promptmaster_studio/
│   ├── cli.py                 # 23 subcommand parsers
│   ├── ui_server.py           # static public/ + REST API
│   ├── mcp_server.py          # 12 JSON-RPC 2.0 tools over stdio
│   └── engine/                # linter, meta_optimizer, cove_and_debate,
│                              # adversarial_jailbreak, tokenizer_estimator,
│                              # template_engine, prompt_diff, version_history
├── public/index.html          # browser workstation
├── tests/                     # pytest suite (incl. test_cli, test_ui_server)
└── scripts/verify_provenance.sh
```

</details>

## License & Attribution

MIT License. Built by **Neal Frazier Tech ([@1nc0gn30](https://github.com/1nc0gn30))** / **[NullAI Platform](https://nullai.tech)**.
