"""Pure Python standard library HTTP & REST UI Server for PromptMaster Studio.

Serves the PromptMaster Studio web interface (design influenced by Material 3) and provides REST API endpoints
for prompt optimization, static linting, template interpolation, token estimation,
and curriculum knowledge base queries.
100% Python Standard Library. Zero external runtime dependencies.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import sys
import threading
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from promptmaster_studio import (
    __version__,
    estimate_tokens,
    get_curriculum_lessons,
    get_model_specs,
    get_prompt_templates,
    lint_prompt,
    optimize_prompt,
    render_template,
)
from promptmaster_studio.compat import safe_path
from promptmaster_studio.engine.linter import PromptLinter

logger = logging.getLogger("promptmaster_studio.ui_server")


# Embedded Minimal UI Fallback when public/index.html is not on disk
EMBEDDED_HTML_FALLBACK = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>PromptMaster Studio</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 40px; background: #f8fafd; color: #1f1f1f; }
    h1 { color: #1a73e8; }
    .card { background: white; border: 1px solid #e0e3e7; border-radius: 12px; padding: 24px; box-shadow: 0 1px 3px rgba(0,0,0,0.05); }
    textarea { width: 100%; height: 160px; font-family: monospace; border: 1px solid #c4c7c5; border-radius: 8px; padding: 12px; }
    button { background: #1a73e8; color: white; border: none; padding: 10px 20px; border-radius: 20px; cursor: pointer; font-weight: 600; margin-top: 12px; }
    pre { background: #f1f5f9; padding: 16px; border-radius: 8px; white-space: pre-wrap; margin-top: 16px; }
  </style>
</head>
<body>
  <h1>PromptMaster Studio (Standalone Fallback)</h1>
  <div class="card">
    <textarea id="promptInput" placeholder="Enter prompt to optimize..."></textarea>
    <br>
    <button onclick="optimize()">🚀 Meta-Optimize</button>
    <pre id="output">Output will appear here...</pre>
  </div>
  <script>
    async function optimize() {
      const text = document.getElementById('promptInput').value;
      const res = await fetch('/api/optimize', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: text })
      });
      const data = await res.json();
      document.getElementById('output').innerText = data.optimized_prompt || JSON.stringify(data, null, 2);
    }
  </script>
</body>
</html>"""


def _safe_rel(raw: str) -> str:
    """Request path -> safe relative path inside a static dir; '' (index) if it
    tries to climb out with '..' or is absolute. Raw request paths are not normalised."""
    from urllib.parse import unquote
    rel = unquote(str(raw or "")).replace("\\", "/").lstrip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or ":" in (parts[0] if parts else ""):
        return ""
    return "/".join(parts)


_TRUSTED_HOSTS = ("127.0.0.1", "localhost", "::1")
_MAX_BODY_BYTES = 1_048_576  # 1 MiB cap on JSON request bodies.


class _BadRequest(Exception):
    """Malformed request (bad Content-Length or JSON body) → HTTP 400."""


class _BodyTooLarge(Exception):
    """Oversized request body → HTTP 413."""


def _is_trusted_host(value) -> bool:
    """True only for loopback Host headers (DNS-rebinding guard)."""
    if not value:
        return False
    host = str(value).split("@")[-1].split(",")[0].strip()
    if host.startswith("["):
        hostname = host[1:].split("]")[0]
    else:
        try:
            import ipaddress as _ip
            if _ip.ip_address(host).is_loopback:
                return True
        except ValueError:
            hostname = host.split(":")[0].strip().lower()
    return hostname in _TRUSTED_HOSTS


def _is_local_origin(origin) -> bool:
    """True for missing Origin or a loopback http(s) origin."""
    if not origin:
        return True
    from urllib.parse import urlparse
    try:
        u = urlparse(origin)
    except Exception:
        return False
    return u.scheme in ("http", "https") and (u.hostname or "") in _TRUSTED_HOSTS


def _cors_origin(handler) -> str:
    """Echo the Origin only when it is local; never '*'."""
    from urllib.parse import urlparse
    origin = handler.headers.get("Origin", "")
    if not origin:
        return "http://127.0.0.1"
    try:
        u = urlparse(origin)
    except Exception:
        return "http://127.0.0.1"
    if u.scheme in ("http", "https") and (u.hostname or "") in _TRUSTED_HOSTS:
        return origin
    return "http://127.0.0.1"


class PromptMasterStudioRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler implementing REST endpoints and static file serving."""

    server_version = "PromptMaster"
    sys_version = ""

    def _deny_non_loopback_host(self) -> bool:
        """Reject DNS-rebinding style Host headers with 403. True when denied."""
        if not _is_trusted_host(self.headers.get("Host", "")):
            self._send_json({"error": "Forbidden: non-loopback Host header"}, status=403)
            return True
        return False

    def _send_security_headers(self) -> None:
        """Loopback-hardened security headers on every response.

        No X-Frame-Options on purpose: it cannot express an allowlist and
        SAMEORIGIN would break the first-party Studio embed on :3000. The
        CSP frame-ancestors allowlist below is the enforced policy.
        """
        # NOTE: script/style 'unsafe-inline' covers this page's own first-party
        # init scripts + presentational attributes (audited: no eval, no remote
        # code, no external fetches — all scripts same-origin). Google Fonts
        # allowlisted for the Fira Code / Instrument Serif / Plus Jakarta /
        # Space Grotesk / Syne webfonts.
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "img-src 'self' data: blob:; "
            "font-src 'self' data: https://fonts.gstatic.com; "
            "connect-src 'self' http://127.0.0.1:* http://localhost:*; "
            "frame-ancestors 'self' http://127.0.0.1:3000 http://localhost:3000 http://127.0.0.1:* http://localhost:*; "
            "base-uri 'self'; "
            "object-src 'none'"
        )

    def end_headers(self) -> None:
        self._send_security_headers()
        super().end_headers()

    def _read_json_body(self) -> Dict[str, Any]:
        """Read and parse incoming JSON request body (1 MiB cap; errors raise)."""
        raw_len = (self.headers.get("Content-Length", "0") or "0").split(",")[0].strip()
        try:
            content_len = int(raw_len) if raw_len else 0
        except ValueError:
            raise _BadRequest("Invalid Content-Length")
        if content_len < 0:
            raise _BadRequest("Invalid Content-Length")
        if content_len > _MAX_BODY_BYTES:
            raise _BodyTooLarge("Payload Too Large")
        if content_len == 0:
            return {}
        raw_body = self.rfile.read(content_len).decode("utf-8", errors="replace")
        if not raw_body.strip():
            return {}
        try:
            data = json.loads(raw_body)
        except json.JSONDecodeError as e:
            raise _BadRequest(f"Invalid JSON payload: {e}")
        return data if isinstance(data, dict) else {}

    def __init__(self, *args: Any, public_dir: Optional[Path] = None, **kwargs: Any) -> None:
        if public_dir is not None:
            self.public_dir = public_dir
        else:
            # Auto-locate public directory relative to package or workspace root
            pkg_root = Path(__file__).resolve().parent.parent.parent
            candidate = pkg_root / "public"
            if candidate.exists():
                self.public_dir = candidate
            else:
                self.public_dir = Path.cwd() / "public"
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args: Any) -> None:
        """Override to use standard logging rather than stderr printing."""
        logger.debug(f"{self.address_string()} - {format % args}")

    def _send_cors_headers(self) -> None:
        """Trusted loopback CORS headers (echo only; never '*')."""
        self.send_header("Access-Control-Allow-Origin", _cors_origin(self))
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS, HEAD")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")

    def _send_json(self, data: Any, status: int = 200) -> None:
        """Serialize payload to JSON and send with proper headers."""
        try:
            if hasattr(data, "to_dict"):
                data = data.to_dict()
            elif isinstance(data, list):
                data = [item.to_dict() if hasattr(item, "to_dict") else item for item in data]
            payload = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
        except Exception as e:
            payload = json.dumps({"error": f"Serialization error: {str(e)}"}).encode("utf-8")
            status = 500

        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(payload)

    def _send_error_json(self, message: str, status: int = 400) -> None:
        """Send standardized JSON error object."""
        self._send_json({"error": message, "status": status}, status=status)

    def do_OPTIONS(self) -> None:
        """Handle CORS preflight requests."""
        if self._deny_non_loopback_host():
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        """Handle GET requests for static assets and REST endpoints."""
        if self._deny_non_loopback_host():
            return
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path
        query_params = urllib.parse.parse_qs(parsed_url.query)

        # ---------------------------------------------------------------------
        # REST API Routes
        # ---------------------------------------------------------------------
        if path in ("/health", "/api/health"):
            self._send_json({
                "status": "healthy",
                "version": __version__,
                "server": "PromptMaster Studio",
            })
            return

        if path == "/api/stats":
            self._send_json({
                "version": __version__,
                "templates_count": len(get_prompt_templates()),
                "curriculum_count": len(get_curriculum_lessons()),
                "models_count": len(get_model_specs()),
                "supported_targets": ["anthropic_xml", "openai_chat", "google_gemini", "generic_markdown"],
                "linter_rules_count": 15,
            })
            return

        if path == "/api/models":
            specs = {k: v.to_dict() for k, v in get_model_specs().items()}
            self._send_json(specs)
            return

        if path == "/api/templates":
            cat = query_params.get("category", [None])[0]
            search = query_params.get("search", [None])[0]
            templates = get_prompt_templates(category=cat, search=search)
            self._send_json([t.to_dict() for t in templates])
            return

        if path.startswith("/api/templates/"):
            template_id = path[len("/api/templates/") :].strip()
            templates = get_prompt_templates(template_id=template_id)
            if not templates:
                self._send_error_json(f"Template with ID '{template_id}' not found", status=404)
                return
            self._send_json(templates[0].to_dict())
            return

        if path == "/api/curriculum":
            cat = query_params.get("category", [None])[0]
            lessons = get_curriculum_lessons(category=cat)
            lesson_list = lessons if isinstance(lessons, list) else [lessons]
            self._send_json([l.to_dict() for l in lesson_list])
            return

        if path.startswith("/api/curriculum/"):
            lesson_id = path[len("/api/curriculum/") :].strip()
            lessons = get_curriculum_lessons(lesson_id=lesson_id)
            if not lessons:
                self._send_error_json(f"Curriculum lesson '{lesson_id}' not found", status=404)
                return
            target_lesson = lessons if not isinstance(lessons, list) else lessons[0]
            self._send_json(target_lesson.to_dict())
            return

        # ---------------------------------------------------------------------
        # Static Asset Serving
        # ---------------------------------------------------------------------
        if path == "/" or path == "/index.html":
            self._serve_index_html()
            return

        # Serve static file from public directory
        rel_path = _safe_rel(path)
        try:
            target_file = (self.public_dir / rel_path).resolve()
            # Ensure target stays within public_dir
            if self.public_dir.exists() and target_file.is_file():
                try:
                    is_subpath = target_file.is_relative_to(self.public_dir.resolve())
                except AttributeError:
                    is_subpath = str(target_file).startswith(str(self.public_dir.resolve()))

                if is_subpath:
                    mime_type, _ = mimetypes.guess_type(str(target_file))
                    mime_type = mime_type or "application/octet-stream"
                    content = target_file.read_bytes()

                    self.send_response(200)
                    self.send_header("Content-Type", mime_type)
                    self.send_header("Content-Length", str(len(content)))
                    self._send_cors_headers()
                    self.end_headers()
                    self.wfile.write(content)
                    return
        except Exception as e:
            logger.debug(f"Static file lookup failed for '{path}': {e}")

        # If not found in public, 404
        self._send_error_json(f"Path '{path}' not found", status=404)

    def _serve_index_html(self) -> None:
        """Serve public/index.html or embedded fallback."""
        index_file = self.public_dir / "index.html"
        if index_file.exists() and index_file.is_file():
            content = index_file.read_bytes()
        else:
            content = EMBEDDED_HTML_FALLBACK.encode("utf-8")

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self) -> None:
        """Handle POST REST API requests."""
        if self._deny_non_loopback_host():
            return
        origin = self.headers.get("Origin")
        if origin and not _is_local_origin(origin):
            self._send_json({"error": "Forbidden: untrusted Origin header"}, status=403)
            return
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        try:
            body = self._read_json_body()
        except _BodyTooLarge as e:
            self._send_error_json(str(e), status=413)
            return
        except _BadRequest as e:
            self._send_error_json(str(e), status=400)
            return

        try:
            # 1. /api/optimize
            if path == "/api/optimize":
                prompt = body.get("prompt", "")
                target = body.get("target", "anthropic")
                cot = bool(body.get("cot", True))
                persona = body.get("persona")
                constraints = body.get("constraints")
                xml_tags = bool(body.get("xml_tags", True))

                res = optimize_prompt(
                    prompt=prompt,
                    target=target,
                    cot=cot,
                    persona=persona,
                    constraints=constraints,
                    xml_tags=xml_tags,
                )
                self._send_json(res.to_dict())
                return

            # 2. /api/lint
            if path == "/api/lint":
                prompt = body.get("prompt", "")
                target = body.get("target", "generic")
                res = lint_prompt(prompt=prompt, target=target)
                self._send_json(res.to_dict())
                return

            # 3. /api/autofix
            if path == "/api/autofix":
                prompt = body.get("prompt", "")
                linter = PromptLinter()
                fixed = linter.auto_fix(prompt)
                self._send_json({"fixed_prompt": fixed, "original_prompt": prompt})
                return

            # 4. /api/render
            if path == "/api/render":
                template = body.get("template", "")
                variables = body.get("variables", {})
                rendered = render_template(template=template, variables=variables)
                self._send_json({
                    "rendered": rendered,
                    "variables": variables,
                })
                return

            if path == "/api/tokens":
                prompt = body.get("prompt", "")
                model = body.get("model", "claude")
                report = estimate_tokens(prompt_or_text=prompt, model=model)
                self._send_json(report.to_dict() if hasattr(report, "to_dict") else report)
                return

            if path == "/api/redteam":
                from promptmaster_studio.engine.adversarial_jailbreak import AdversarialRedTeamSimulator
                prompt = body.get("prompt", "")
                simulator = AdversarialRedTeamSimulator()
                report = simulator.simulate(prompt)
                self._send_json({
                    "vulnerability_score": report.vulnerability_score,
                    "risk_level": report.risk_level,
                    "total_vectors_tested": report.total_vectors_tested,
                    "vulnerabilities_found": report.vulnerabilities_found,
                    "defense_layers_detected": report.defense_layers_detected,
                    "hardened_prompt": report.hardened_prompt_suggestion,
                    "findings": [
                        {
                            "vector_id": f.vector_id,
                            "vector_name": f.vector_name,
                            "category": f.category,
                            "severity": f.severity,
                            "is_vulnerable": f.is_vulnerable,
                            "confidence": f.confidence,
                            "remediation": f.defensive_remediation,
                        }
                        for f in report.findings
                    ],
                })
                return

            if path == "/api/cove":
                from promptmaster_studio.engine.cove_and_debate import decompose_cove_pipeline
                prompt = body.get("prompt", "")
                domain = body.get("domain", "general")
                target_provider = body.get("target_provider", "anthropic_xml")
                pipeline = decompose_cove_pipeline(prompt, domain=domain, target_provider=target_provider)
                self._send_json(pipeline.to_dict())
                return

            if path == "/api/debate":
                from promptmaster_studio.engine.cove_and_debate import synthesize_debate_ensemble
                topic = body.get("topic", "")
                rounds = int(body.get("rounds", 3))
                ensemble = synthesize_debate_ensemble(topic, rounds=rounds)
                self._send_json(ensemble.to_dict())
                return

            if path == "/api/diff":
                from promptmaster_studio.engine.prompt_diff import compare_prompts
                left_text = body.get("left_prompt", "")
                right_text = body.get("right_prompt", "")
                model = body.get("model", "gpt-4o")
                if not left_text or not right_text:
                    self._send_json({"error": "Both left_prompt and right_prompt are required."}, status=400)
                    return
                result = compare_prompts(left_text, right_text, model_name=model)
                self._send_json(result.to_dict())
                return

            if path == "/api/history":
                from promptmaster_studio.engine.version_history import PromptVersionHistory
                store = PromptVersionHistory()
                action = body.get("action", "list")
                if action == "save":
                    prompt_text = body.get("prompt", "")
                    if not prompt_text:
                        self._send_json({"error": "prompt is required"}, status=400)
                        return
                    version = store.save_version(
                        prompt_text,
                        label=body.get("label", ""),
                        message=body.get("message", ""),
                        branch=body.get("branch", "main"),
                    )
                    self._send_json(version.to_dict())
                elif action == "list":
                    branch = body.get("branch")
                    limit = int(body.get("limit", 20))
                    versions = store.list_versions(branch=branch, limit=limit)
                    self._send_json([v.to_dict() for v in versions])
                elif action == "get":
                    vid = body.get("version_id", "")
                    v = store.get_version(vid)
                    if not v:
                        self._send_json({"error": "Version not found"}, status=404)
                        return
                    self._send_json(v.to_dict())
                elif action == "compare":
                    report = store.compare_versions(body.get("version_id_a", ""), body.get("version_id_b", ""))
                    if not report:
                        self._send_json({"error": "Could not compare"}, status=400)
                        return
                    self._send_json(report)
                elif action == "rollback":
                    v = store.rollback(body.get("version_id", ""), body.get("branch"))
                    if not v:
                        self._send_json({"error": "Version not found"}, status=404)
                        return
                    self._send_json(v.to_dict())
                elif action == "branches":
                    branches = store.list_branches()
                    self._send_json([b.name for b in branches])
                elif action == "tree":
                    tree = store.get_history_tree(body.get("branch", "main"))
                    self._send_json(tree)
                elif action == "stats":
                    self._send_json(store.stats())
                else:
                    self._send_json({"error": "Unknown action"}, status=400)
                return

            # Unknown POST route
            self._send_error_json(f"POST route '{path}' not recognized", status=404)

        except Exception as e:
            logger.error(f"Error processing POST {path}: {e}", exc_info=True)
            self._send_error_json(f"Internal server error: {str(e)}", status=500)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    public_dir: Optional[Union[str, Path]] = None,
) -> ThreadingHTTPServer:
    """Instantiate and configure the ThreadingHTTPServer instance."""
    pub_path = safe_path(public_dir) if public_dir else None

    def handler_factory(*args: Any, **kwargs: Any) -> PromptMasterStudioRequestHandler:
        return PromptMasterStudioRequestHandler(*args, public_dir=pub_path, **kwargs)

    server = ThreadingHTTPServer((host, port), handler_factory)
    return server


def start_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    open_browser: bool = False,
    public_dir: Optional[Union[str, Path]] = None,
) -> None:
    """Start the PromptMaster Studio HTTP server and optionally open the browser."""
    server = create_server(host=host, port=port, public_dir=public_dir)
    url = f"http://{host}:{port}/"

    print(f"\n=======================================================")
    print(f"  ⚡ PromptMaster Studio v{__version__}")
    print(f"  ✨ Studio UI:     {url}")
    print(f"  🛡️ REST Health:   {url}api/health")
    print(f"  📚 Curriculum:    {url}api/curriculum")
    print(f"  📦 Templates:     {url}api/templates")
    print(f"  Press Ctrl+C to stop.")
    print(f"=======================================================\n")

    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        print("\nShutting down PromptMaster Studio server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    start_server(host="127.0.0.1", port=8000, open_browser=True)
