"""A local workbench: paste a scene, plan it with AI, edit the plan and watch the previz redraw.

Runs on the standard library only, bound to localhost. ``frame serve`` starts it.
"""

from __future__ import annotations

import json
import threading
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path

from . import fountain, plan as plan_mod, render
from .llm import LLMError, pick
from .planner import plan_scene

MAX_BODY = 2_000_000
JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()


def _example() -> dict:
    root = Path(__file__).resolve().parents[2] / "examples" / "last-train"
    if (root / "scene.fountain").exists():
        shots = json.loads((root / "shots.json").read_text(encoding="utf-8")) if (root / "shots.json").exists() else None
        return {"script": (root / "scene.fountain").read_text(encoding="utf-8"), "shots": shots}
    return {"script": "INT. ROOM - DAY\n\nSomeone waits.\n", "shots": None}


def _scenes(text: str) -> list[dict]:
    script = fountain.parse(text)
    return [{"n": s.n, "heading": s.heading, "beats": len(s.beats), "seconds": s.seconds} for s in script.scenes]


def _render(text: str, shots: dict) -> dict:
    script = fountain.parse(text)
    p = plan_mod.build(shots)
    scene = script.scene(p.scene)
    plan_mod.check(p, scene)
    return {"summary": p.summary(), "ok": p.ok, "html": render.page(p, scene)}


def _run_job(job_id: str, text: str, scene: int, rounds: int, backend: str, model: str | None) -> None:
    job = JOBS[job_id]

    def log(msg: str) -> None:
        with _LOCK:
            job["log"].append(msg)

    try:
        script = fountain.parse(text)
        if not script.scenes:
            raise ValueError("no scene found: start it with a heading like INT. KITCHEN - NIGHT")
        out = plan_scene(script, pick(backend, model), scene, rounds, log)
        with _LOCK:
            job["shots"], job["state"] = out.data, "done"
    except (LLMError, ValueError, KeyError) as e:
        with _LOCK:
            job["state"], job["error"] = "error", str(e)


class Handler(BaseHTTPRequestHandler):
    server_version = "frame"
    backend = "auto"
    model: str | None = None

    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code: int = 200) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

    def do_GET(self):  # noqa: N802
        if self.path in ("/", "/index.html"):
            html = resources.files("frame").joinpath("web.html").read_text(encoding="utf-8")
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if self.path == "/api/example":
            return self._json(_example())
        if self.path.startswith("/api/job/"):
            job = JOBS.get(self.path.rsplit("/", 1)[-1])
            if not job:
                return self._json({"error": "no such job"}, 404)
            with _LOCK:
                return self._json(dict(job))
        return self._json({"error": "not found"}, 404)

    def do_POST(self):  # noqa: N802
        origin = self.headers.get("Origin")
        if origin and origin.split("//", 1)[-1] != self.headers.get("Host"):
            return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
        try:
            data = self._body()
            if self.path == "/api/scenes":
                return self._json({"scenes": _scenes(data.get("script", ""))})
            if self.path == "/api/render":
                return self._json(_render(data.get("script", ""), data.get("shots") or {}))
            if self.path == "/api/plan":
                job_id = uuid.uuid4().hex[:12]
                JOBS[job_id] = {"state": "running", "log": [], "shots": None, "error": None}
                rounds = max(0, min(int(data.get("rounds", 3)), 6))
                threading.Thread(
                    target=_run_job,
                    args=(job_id, data.get("script", ""), int(data.get("scene", 1)), rounds,
                          data.get("backend") or self.backend, self.model),
                    daemon=True,
                ).start()
                return self._json({"job": job_id})
        except (ValueError, KeyError, TypeError, IndexError) as e:
            return self._json({"error": f"{type(e).__name__}: {e}"}, 400)
        return self._json({"error": "not found"}, 404)


def serve(host: str = "127.0.0.1", port: int = 8766, backend: str = "auto",
          model: str | None = None, open_browser: bool = True) -> int:
    Handler.backend, Handler.model = backend, model
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}/"
    print(f"Frame workbench on {url}  (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0
