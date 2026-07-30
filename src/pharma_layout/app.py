"""A local page for running the generator without a terminal.

The tool is a command line, and a command line is a wall the people who most
need the drawing cannot get over. This is the front door: double-click a
launcher, a page opens in the browser already on the machine, drop the Equipment
Matrix on it, and the floor plan appears beside the full run report.

**The standard library only, and deliberately.** A desktop toolkit means an
install step on at least one of the two platforms this has to work on -- Tk is
absent from the Python this project runs on today -- and an install step is the
same wall in a different place. ``http.server`` and ``webbrowser`` are present in
every CPython on both macOS and Windows, so the launcher on either platform is
three lines and needs nothing that is not already there.

**It is a front end and nothing more.** Every run goes through the same
:func:`~pharma_layout.pipeline.generate` and prints the same report as
``pharmalayout generate``. Nothing here decides anything about a layout, so the
determinism contract is untouched: the same workbook produces the same bytes
whether it arrives through this page or through the terminal.

**Local only.** The server binds the loopback address, so it is reachable from
this machine and no other. It is a convenience wrapper around a local file, not
a service: there is no account, nothing is uploaded anywhere, and closing the
window ends it.
"""

from __future__ import annotations

import json
import threading
import webbrowser
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from pharma_layout import __version__
from pharma_layout.cli import run_summary
from pharma_layout.config.loader import load_config
from pharma_layout.errors import PharmaLayoutError
from pharma_layout.pipeline import RunContext, generate

__all__ = ["serve"]

#: Only these arrive from the page, and only these are ever served back.
_MEDIA = {
    ".svg": "image/svg+xml",
    ".json": "application/json",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain; charset=utf-8",
}
#: Workbook formats the ingest stage reads.
_ACCEPTED = (".xlsx", ".xlsm")
#: Refuse an upload larger than this rather than reading it into memory.
_MAX_UPLOAD = 64 * 1024 * 1024


@dataclass
class Session:
    """Where this instance writes, and what the last run produced.

    The artifact list is an allow-list as well as a record: the page can ask for
    a file by name, and only a name this run actually wrote is served. A handler
    that joined a user-supplied name onto a directory would be a path traversal.
    """

    root: Path
    artifacts: dict[str, Path] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)


def _safe_stem(name: str) -> str:
    """A directory name from an uploaded filename, with the path stripped.

    The browser sends whatever the file was called. Taking only the final
    component and keeping a conservative character set means a name cannot
    reach outside the output directory, whatever it claims to be.

    The extension is taken off by name rather than through ``Path.stem``, which
    reads a leading-dot name as having no suffix at all: a file called exactly
    ``.xlsx`` would otherwise put the run in a hidden directory the person who
    started it would never find. A name that is nothing but an extension has no
    stem to use, and falls back.
    """
    stem = Path(name.replace("\\", "/")).name
    cleaned = "".join(c if c.isalnum() or c in "-_." else "-" for c in stem)
    for suffix in _ACCEPTED:
        if cleaned.lower().endswith(suffix):
            cleaned = cleaned[: -len(suffix)]
            break
    return cleaned.strip(".")[:60] or "layout"


class _Handler(BaseHTTPRequestHandler):
    """Three routes: the page, a run, and a file the run produced."""

    server_version = f"pharmalayout/{__version__}"
    session: Session

    # ------------------------------------------------------------------ routes

    def do_GET(self) -> None:  # http.server's own spelling
        path, _, query = self.path.partition("?")
        if path == "/":
            self._send(HTTPStatus.OK, "text/html; charset=utf-8", PAGE.encode("utf-8"))
        elif path == "/artifact":
            self._artifact(query)
        else:
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"not found")

    def do_POST(self) -> None:
        if self.path != "/run":
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"not found")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "The upload had no readable length."})
            return
        if length <= 0:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "No file arrived. Try choosing it again."})
            return
        if length > _MAX_UPLOAD:
            self._json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": f"That file is larger than the {_MAX_UPLOAD // (1024 * 1024)} MB limit."},
            )
            return

        name = self.headers.get("X-Filename", "matrix.xlsx")
        if not name.lower().endswith(_ACCEPTED):
            self._json(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {"error": f"Choose an Excel workbook ({' or '.join(_ACCEPTED)}). Got {name!r}."},
            )
            return

        body = self.rfile.read(length)
        with self.session.lock:
            self._json(HTTPStatus.OK, self._run(name, body))

    # ----------------------------------------------------------------- running

    def _run(self, name: str, body: bytes) -> dict[str, Any]:
        """One generation, reported exactly as the terminal reports it."""
        out = self.session.root / _safe_stem(name)
        out.mkdir(parents=True, exist_ok=True)
        source = out / Path(name.replace("\\", "/")).name
        source.write_bytes(body)

        try:
            config = load_config(project_dir=source.parent)
            result = generate(source, RunContext.build(config, out))
        except PharmaLayoutError as exc:
            # The error classes already carry a remediation written for a
            # person. Rendering it whole is more use than a status code.
            return {"ok": False, "error": exc.render()}

        self.session.artifacts = {p.name: p for p in result.artifacts if p.suffix in _MEDIA}
        drawing = next((p.name for p in result.artifacts if p.suffix == ".svg"), None)
        counts = result.model.counts
        blocking = [r.gate_id for r in result.validation.blocking]
        return {
            "ok": not blocking,
            "log": run_summary(result, config),
            "drawing": drawing,
            "files": sorted(self.session.artifacts),
            "folder": str(out),
            "headline": (
                f"{counts.rooms} rooms across {counts.room_rows} rows, "
                f"{counts.corridors} corridors, {counts.sheets} sheet"
                f"{'s' if counts.sheets != 1 else ''}."
            ),
            "blocking": blocking,
            "review": len(result.model.open_items),
        }

    def _artifact(self, query: str) -> None:
        wanted = ""
        for pair in query.split("&"):
            key, _, value = pair.partition("=")
            if key == "name":
                wanted = value
        path = self.session.artifacts.get(wanted)
        if path is None or not path.is_file():
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"no such artifact")
            return
        self._send(HTTPStatus.OK, _MEDIA[path.suffix], path.read_bytes())

    # ------------------------------------------------------------------ output

    def _send(self, status: HTTPStatus, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        self._send(status, "application/json", json.dumps(payload).encode("utf-8"))

    def log_message(self, format: str, *args: Any) -> None:
        """Silence the per-request access log; the page is the interface."""


def serve(out_dir: Path, *, port: int = 0, open_browser: bool = True) -> None:
    """Run the local page until interrupted.

    ``port`` defaults to 0, which asks the operating system for a free one --
    so a second copy cannot fail to start because the first is still running.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    handler = type("Handler", (_Handler,), {"session": Session(root=out_dir)})
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        url = f"http://127.0.0.1:{httpd.server_address[1]}/"
        print(f"PharmaLayout is running at {url}")
        print(f"Drawings are saved in {out_dir}")
        print("Leave this window open while you use it. Press Ctrl-C here to stop.")
        if open_browser:
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PharmaLayout</title>
<style>
  :root {
    --paper: #FAF6EF; --ink: #2C2A26; --soft: #57534B; --muted: #8A857A;
    --line: #DCD5C6; --card: #FFFDF8; --accent: #8A6E2E; --accent-bg: #F7EEDA;
    --good: #2A6B45; --bad: #8A2E2E;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 0 24px 64px; background: var(--paper); color: var(--ink);
    font: 15px/1.55 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif;
  }
  main { max-width: 1080px; margin: 0 auto; }
  header { padding: 40px 0 24px; border-bottom: 1px solid var(--line); margin-bottom: 32px; }
  h1 { margin: 0; font: 700 30px/1.2 Georgia, "Times New Roman", serif; }
  .lede { margin: 8px 0 0; color: var(--soft); max-width: 62ch; }
  #drop {
    border: 2px dashed var(--line); border-radius: 12px; background: var(--card);
    padding: 56px 24px; text-align: center; cursor: pointer; transition: .15s;
  }
  #drop:hover, #drop.over { border-color: var(--accent); background: var(--accent-bg); }
  #drop.busy { cursor: progress; opacity: .6; }
  #drop strong { display: block; font-size: 19px; margin-bottom: 6px; }
  #drop span { color: var(--muted); font-size: 14px; }
  input[type=file] { display: none; }
  #status { margin: 24px 0 0; padding: 16px 20px; border-radius: 10px; display: none; }
  #status.show { display: block; }
  #status.working { background: var(--accent-bg); color: var(--accent); }
  #status.good { background: #E7F0E9; color: var(--good); }
  #status.bad { background: #F6E7E7; color: var(--bad); }
  #status b { display: block; font-size: 17px; margin-bottom: 4px; }
  #result { display: none; margin-top: 32px; }
  #result.show { display: block; }
  .files { display: flex; flex-wrap: wrap; gap: 10px; margin: 0 0 20px; }
  .files a {
    display: inline-block; padding: 8px 14px; border: 1px solid var(--line);
    border-radius: 999px; background: var(--card); color: var(--ink);
    text-decoration: none; font-size: 14px;
  }
  .files a:hover { border-color: var(--accent); color: var(--accent); }
  .where { color: var(--muted); font-size: 13px; margin: 0 0 24px; word-break: break-all; }
  figure { margin: 0 0 32px; border: 1px solid var(--line); border-radius: 10px;
           background: var(--card); padding: 12px; }
  figure img { display: block; width: 100%; height: auto; }
  details { border-top: 1px solid var(--line); padding-top: 20px; }
  summary { cursor: pointer; font-weight: 600; }
  pre {
    margin: 16px 0 0; padding: 18px; background: var(--card); border: 1px solid var(--line);
    border-radius: 10px; overflow-x: auto; white-space: pre-wrap; word-break: break-word;
    font: 12.5px/1.6 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; color: var(--soft);
  }
  footer { margin-top: 48px; color: var(--muted); font-size: 13px; }
</style>
</head>
<body>
<main>
  <header>
    <h1>PharmaLayout</h1>
    <p class="lede">Turn an Equipment Matrix into a conceptual facility floor plan.
      Choose the spreadsheet below. Nothing leaves this computer.</p>
  </header>

  <div id="drop" tabindex="0" role="button" aria-label="Choose an Equipment Matrix spreadsheet">
    <strong>Drop your Equipment Matrix here</strong>
    <span>or click to choose a file &nbsp;·&nbsp; .xlsx or .xlsm</span>
  </div>
  <input type="file" id="file" accept=".xlsx,.xlsm">

  <div id="status"></div>

  <section id="result">
    <div class="files" id="files"></div>
    <p class="where" id="where"></p>
    <figure id="figure"><img id="drawing" alt="The generated floor plan"></figure>
    <details open>
      <summary>Full run report</summary>
      <pre id="log"></pre>
    </details>
  </section>

  <footer>Every value on the drawing is reproduced from the registers in File 1,
    which remain the authoritative source.</footer>
</main>
<script>
  const drop = document.getElementById('drop');
  const file = document.getElementById('file');
  const status = document.getElementById('status');
  const result = document.getElementById('result');
  let busy = false;

  const say = (kind, head, body) => {
    status.className = 'show ' + kind;
    status.innerHTML = '';
    const b = document.createElement('b');
    b.textContent = head;
    status.appendChild(b);
    if (body) status.appendChild(document.createTextNode(body));
  };

  drop.addEventListener('click', () => { if (!busy) file.click(); });
  drop.addEventListener('keydown', e => {
    if (!busy && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); file.click(); }
  });
  file.addEventListener('change', () => { if (file.files[0]) send(file.files[0]); });

  ['dragenter', 'dragover'].forEach(t => drop.addEventListener(t, e => {
    e.preventDefault(); if (!busy) drop.classList.add('over');
  }));
  ['dragleave', 'drop'].forEach(t => drop.addEventListener(t, e => {
    e.preventDefault(); drop.classList.remove('over');
  }));
  drop.addEventListener('drop', e => {
    if (!busy && e.dataTransfer.files[0]) send(e.dataTransfer.files[0]);
  });

  async function send(f) {
    busy = true;
    drop.classList.add('busy');
    result.classList.remove('show');
    say('working', 'Working on ' + f.name + '\\u2026', 'This usually takes a few seconds.');
    try {
      const res = await fetch('/run', {
        method: 'POST',
        headers: { 'X-Filename': f.name, 'Content-Type': 'application/octet-stream' },
        body: f,
      });
      const data = await res.json();
      if (data.error) { say('bad', 'That did not work.', ' ' + data.error); return; }
      show(data);
    } catch (err) {
      say('bad', 'Could not reach the generator.',
          ' Is the window that started it still open? (' + err + ')');
    } finally {
      busy = false;
      drop.classList.remove('busy');
    }
  }

  function show(data) {
    const review = data.review
      ? ' ' + data.review + ' item' + (data.review === 1 ? '' : 's') + ' need a reviewer\\u2019s ' +
        'confirmation \\u2014 they are listed at the end of the run report.'
      : '';
    if (data.ok) {
      say('good', 'Done. ' + data.headline, ' Every quality check passed.' + review);
    } else {
      say('bad', 'Generated, but ' + data.blocking.length + ' check(s) failed.',
          ' ' + data.blocking.join(', ') + '. The drawing is below so you can see what failed.' +
          review);
    }
    document.getElementById('log').textContent = data.log.join('\\n');
    document.getElementById('where').textContent = 'Saved in ' + data.folder;

    const files = document.getElementById('files');
    files.innerHTML = '';
    for (const name of data.files) {
      const a = document.createElement('a');
      a.href = '/artifact?name=' + encodeURIComponent(name);
      a.download = name;
      a.textContent = name;
      files.appendChild(a);
    }
    const figure = document.getElementById('figure');
    if (data.drawing) {
      document.getElementById('drawing').src =
        '/artifact?name=' + encodeURIComponent(data.drawing) + '&t=' + Date.now();
      figure.style.display = '';
    } else {
      figure.style.display = 'none';
    }
    result.classList.add('show');
    result.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
</script>
</body>
</html>
"""
