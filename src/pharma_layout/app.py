"""A local page for running the generator without a terminal.

The tool is a command line, and a command line is a wall the people who most
need the drawing cannot get over. This is the front door: double-click a
launcher, a page opens in the browser already on the machine, drop the Equipment
Matrix on it, and the floor plan appears beside the full run report.

**Three steps, because the middle one is the point.** Reading the workbook,
resolving its rooms and deciding what could not be decided from it all happen
before anything is drawn -- so the page can stop there and show the reviewer
what the generator had to assume, *for their file*, with the rooms named. Six
such items on ``tests/fixtures/calibration.xlsx``. A blank settings form would
ask a hundred questions and get none of them; this asks the handful the input
actually left open. The answers come back as configuration overrides, which is what makes them
land in the config digest and Appendix A rather than in somebody's memory.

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
from collections.abc import Mapping
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any, Final

from pharma_layout import __version__
from pharma_layout.cli import run_summary
from pharma_layout.config.coherence import RULES
from pharma_layout.config.controls import (
    Control,
    controls,
    presets,
    split_settings,
    uppercase_keys,
)
from pharma_layout.config.loader import load_config, write_project_config
from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.digest import digest_of
from pharma_layout.errors import PharmaLayoutError
from pharma_layout.ingest.workbook import options_in, sheets_in
from pharma_layout.model.entities import ProvenanceNote
from pharma_layout.naming import artifact_name
from pharma_layout.pipeline import RunContext, derive, extract, generate, normalize
from pharma_layout.validate.gate import registry

__all__ = ["serve"]

#: The two weights the page sets type in, shipped with the package under the
#: SIL Open Font Licence (``web/OFL.txt``). An explicit tuple rather than a
#: directory listing: the page asks for a name, and only a name in here
#: resolves -- the same allow-list discipline the artifact route uses, for the
#: same reason.
#:
#: Served rather than inlined as base64. A data URI would add a third to their
#: size and bury a quarter of a megabyte of payload in the middle of a
#: stylesheet nobody could then edit. They come from the same server that
#: served the page, so there is still nothing external to fail: the offline
#: guarantee is about *remote* requests, not about a single file.
_FONTS: Final = ("JetBrainsMono-Regular.woff2", "JetBrainsMono-Bold.woff2")

#: Only these arrive from the page, and only these are ever served back. The
#: register workbooks are here because they are the governing documents the
#: drawing defers to -- a page that draws the floor plan and cannot hand over
#: the registers it points at is offering the reader half the package.
_MEDIA = {
    ".svg": "image/svg+xml",
    ".json": "application/json",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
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

    ``uploads`` is the same idea for the other direction. Step two hands back a
    token rather than a path, and step three exchanges the token for the file it
    stands for -- so the workbook a run reads is always one this server wrote,
    never a path the page supplied.
    """

    root: Path
    artifacts: dict[str, Path] = field(default_factory=dict)
    uploads: dict[str, Path] = field(default_factory=dict)
    #: The equipment option chosen for an upload that stacks several. Held
    #: against the token rather than resent with the run, so the value the
    #: pipeline reads is one this server recorded and not one the page asserts.
    options: dict[str, str] = field(default_factory=dict)
    #: The worksheet chosen for an upload whose workbook carries more than one
    #: readable table. Held beside the option for the same reason: what the page
    #: hands back is a name for something this server already resolved.
    sheets: dict[str, str] = field(default_factory=dict)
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
        elif path.startswith("/font/"):
            self._font(path.removeprefix("/font/"))
        else:
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"not found")

    def do_POST(self) -> None:
        if self.path == "/prepare":
            self._prepare()
        elif self.path == "/review":
            self._choose()
        elif self.path == "/save-config":
            self._save_config()
        elif self.path == "/run":
            self._generate()
        else:
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"not found")

    # --------------------------------------------------------------- step two

    def _prepare(self) -> None:
        """Read the workbook and resolve its rooms, but draw nothing.

        This is the whole reason the flow has a middle: extract, normalize and
        derive answer "what did the input leave open?" and none of them needs a
        renderer. A reviewer sees the questions before a sheet exists, which is
        the only order in which answering them is worth anything.
        """
        body = self._upload()
        if body is None:
            return
        name, data = body
        out = self.session.root / _safe_stem(name)
        out.mkdir(parents=True, exist_ok=True)
        source = out / Path(name.replace("\\", "/")).name
        source.write_bytes(data)

        token = _safe_stem(name)
        # Under the lock: three dicts have to move together. `ThreadingHTTPServer`
        # serves concurrently, and a second upload interleaving here would leave
        # the new workbook registered against the previous one's sheet and
        # option -- a choice nobody made, applied to a file nobody picked it for.
        with self.session.lock:
            self.session.uploads[token] = source
            self.session.options.pop(token, None)
            self.session.sheets.pop(token, None)

        try:
            config = load_config(project_dir=source.parent)
            stacked = options_in(source, config)
        except PharmaLayoutError as exc:
            self._json(HTTPStatus.OK, {"ok": False, "error": exc.render()})
            return

        # A workbook that stacks options is asked about rather than refused.
        # `read_matrix` will not guess between them -- the choice changes the
        # equipment set and therefore every coordinate on the sheet -- and on
        # a command line the operator answers by rerunning with `--option`. A
        # page has one upload and a person in front of it, so it asks here.
        if len(stacked) > 1:
            self._json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "token": token,
                    "filename": Path(name.replace("\\", "/")).name,
                    "needs_option": True,
                    "options": [{"value": o.value, "rows": o.rows} for o in stacked],
                    "sheets": self._sheet_list(source, config, None),
                },
            )
            return

        self._review(token, source)

    def _choose(self) -> None:
        """Record the worksheet and equipment option for an upload, and review it.

        Both are held here against the token rather than sent back with the
        run, for the same reason the workbook is: what the page hands over is a
        name for something this server already resolved, never a value the run
        takes on trust. Re-choosing replaces, so going back and picking again
        re-reviews rather than compounding.

        Changing the worksheet clears the option. Options are rows *of a
        sheet*, so one carried across from another table would name a value the
        new one may not contain -- and the run would fail on a choice nobody
        made for it.
        """
        payload = self._payload()
        if payload is None:
            return
        token = str(payload.get("token", ""))
        source = self.session.uploads.get(token)
        if source is None or not source.is_file():
            self._json(
                HTTPStatus.BAD_REQUEST,
                {"error": "That upload is no longer available. Choose the workbook again."},
            )
            return

        settings = payload.get("settings") or {}
        if not isinstance(settings, dict):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "The settings were not a mapping."})
            return

        # A preview asks what a setting *would* do to the review already on
        # screen: it reads the same workbook, the same worksheet and the same
        # option, and only the overrides differ. So it records no choice and
        # re-offers none -- a keystroke in a text field must not be able to
        # clear an equipment option somebody picked a screen ago.
        if payload.get("preview"):
            self._review(token, source, settings=settings, preview=True)
            return

        # A field the page omitted and a field it sent empty are different
        # answers: "leave this as it was" against "nothing is chosen". Folding
        # the two together would let a re-review silently keep a stale option
        # the person had just cleared.
        # Read-modify-write across two dicts, so it is one critical section
        # rather than two atomic operations that can be split apart.
        with self.session.lock:
            sheet = _chosen(payload, "sheet")
            if sheet and sheet != self.session.sheets.get(token):
                self.session.sheets[token] = sheet
                self.session.options.pop(token, None)

            option = _chosen(payload, "option")
            if option:
                self.session.options[token] = option
            chosen_sheet = self.session.sheets.get(token)

        try:
            config = load_config(project_dir=source.parent)
            stacked = options_in(source, config, sheet=chosen_sheet)
        except PharmaLayoutError as exc:
            self._json(HTTPStatus.OK, {"ok": False, "error": exc.render()})
            return

        offered = {o.value for o in stacked}
        with self.session.lock:
            unanswered = len(stacked) > 1 and self.session.options.get(token) not in offered
            if unanswered:
                self.session.options.pop(token, None)
        if unanswered:
            self._json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "token": token,
                    "filename": source.name,
                    "needs_option": True,
                    "options": [{"value": o.value, "rows": o.rows} for o in stacked],
                    "sheets": self._sheet_list(source, config, self.session.sheets.get(token)),
                },
            )
            return

        self._review(token, source)

    def _sheet_list(
        self, source: Path, config: ResolvedConfig, forced: str | None
    ) -> list[dict[str, Any]]:
        """Every worksheet that reads as a matrix, and which one is being read."""
        found = sheets_in(source, config)
        return [
            {
                "name": c.name,
                "fields": c.total_hits,
                "chosen": c.name == forced if forced else c.chosen,
            }
            for c in found
        ]

    def _review(
        self,
        token: str,
        source: Path,
        *,
        settings: Mapping[str, Any] | None = None,
        preview: bool = False,
    ) -> None:
        """Extract, normalize and derive, and answer with what the input left open.

        Also the live preview. Deriving a facility costs a few tens of
        milliseconds and writes nothing, so the page can ask what a setting
        *would* do before anybody commits to a drawing -- and a setting whose
        effect is visible is a setting nobody has to guess about. The preview
        resolves its configuration through exactly the same function the run
        does, because a preview that disagreed with the run it previews would
        be worse than no preview at all.
        """
        sheet = self.session.sheets.get(token)
        option = self.session.options.get(token)
        try:
            config = _configured(source.parent, settings or {})
            ctx = RunContext.build(config, source.parent, sheet=sheet, option=option)
            records = normalize(extract(source, ctx), ctx)
            model = derive(records, ctx, input_digest=digest_of({"n": len(records)}, length=16))
        except PharmaLayoutError as exc:
            # Flagged as a preview failure so the page can put it against the
            # control that caused it rather than treating it as a dead end.
            # These are the refusals -- an out-of-range number, an incoherent
            # pair of settings -- that otherwise surface only at Generate.
            self._json(HTTPStatus.OK, {"ok": False, "preview": preview, "error": exc.render()})
            return

        answer: dict[str, Any] = {
            "ok": True,
            "preview": preview,
            "token": token,
            "filename": source.name,
            "option": option,
            "sheet": sheet,
            "sheets": self._sheet_list(source, config, sheet),
            "summary": {
                "products": len(model.drugs),
                "rows": len(model.records),
                "rooms": len(model.rooms),
                "shared": sum(1 for r in model.rooms if len(r.drugs) > 1),
            },
            "products": list(model.drugs),
            "assumptions": [_assumption(note) for note in model.open_items],
        }
        # The controls are deliberately absent from a preview. They carry the
        # current value, so re-sending them would re-render the widget the
        # reviewer is typing into -- and the preview fires on every keystroke.
        if not preview:
            answer["groups"] = _settings(config)
            answer["presets"] = _presets()
            answer["coherence"] = _coherence()
        self._json(HTTPStatus.OK, answer)

    # ------------------------------------------------------- remembering them

    def _save_config(self) -> None:
        """Record the current answers as this workbook's project defaults.

        The page's prompt asks about anything whose value still comes from the
        packaged pack. This is how that stops being asked: the answers go into
        ``layout.config.json`` beside the workbook, which is a layer the loader
        already reads -- so the next run picks them up whether it comes from
        this page or from ``pharmalayout generate``, and the prompt reports the
        row as answered without a special case anywhere.
        """
        payload = self._payload()
        if payload is None:
            return
        token = str(payload.get("token", ""))
        source = self.session.uploads.get(token)
        if source is None or not source.is_file():
            self._json(
                HTTPStatus.BAD_REQUEST,
                {"error": "That upload is no longer available. Choose the workbook again."},
            )
            return
        settings = payload.get("settings") or {}
        if not isinstance(settings, dict):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "The settings were not a mapping."})
            return

        # Pack selections are excluded rather than silently written. Recording
        # `sharing.policy_id` as a leaf would relabel the model without loading
        # the criteria the label stands for -- the defect `PACK_CONTROLS` exists
        # to prevent -- so it is named as skipped instead of quietly lost.
        packs, values = split_settings(settings, uppercase=uppercase_keys(load_config()))
        if not values:
            self._json(
                HTTPStatus.OK,
                {"ok": False, "error": "Nothing to save: no setting has been changed."},
            )
            return
        try:
            with self.session.lock:
                path = write_project_config(source.parent, values)
        except PharmaLayoutError as exc:
            self._json(HTTPStatus.OK, {"ok": False, "error": exc.render()})
            return
        self._json(
            HTTPStatus.OK,
            {"ok": True, "path": str(path), "keys": sorted(values), "skipped": sorted(packs)},
        )

    # ------------------------------------------------------------- step three

    def _generate(self) -> None:
        payload = self._payload()
        if payload is None:
            return

        token = str(payload.get("token", ""))
        source = self.session.uploads.get(token)
        if source is None or not source.is_file():
            self._json(
                HTTPStatus.BAD_REQUEST,
                {"error": "That upload is no longer available. Choose the workbook again."},
            )
            return

        settings = payload.get("settings") or {}
        if not isinstance(settings, dict):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "The settings were not a mapping."})
            return

        # Gate downgrades arrive per run rather than being remembered against
        # the upload. Shipping past a failed check is a decision about one
        # drawing, and a sticky one would silence the same gate on the next run
        # without anybody choosing to.
        allow = payload.get("allow_fail") or []
        if not isinstance(allow, list) or not all(isinstance(gate, str) for gate in allow):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "The gate list was not a list of ids."})
            return
        unknown = sorted(set(allow) - set(registry.ids()))
        if unknown:
            self._json(HTTPStatus.BAD_REQUEST, {"error": f"No such gate: {', '.join(unknown)}."})
            return

        with self.session.lock:
            self._json(HTTPStatus.OK, self._run(source, settings, token, tuple(allow)))

    # ----------------------------------------------------------------- running

    def _payload(self) -> dict[str, Any] | None:
        """The JSON body of a POST, or None with the failure already answered."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "The request did not arrive intact."})
            return None
        if not isinstance(body, dict):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "The request was not a mapping."})
            return None
        return body

    def _upload(self) -> tuple[str, bytes] | None:
        """The shared guard for a file arriving on the wire."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "The upload had no readable length."})
            return None
        if length <= 0:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "No file arrived. Try choosing it again."})
            return None
        if length > _MAX_UPLOAD:
            self._json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": f"That file is larger than the {_MAX_UPLOAD // (1024 * 1024)} MB limit."},
            )
            return None
        name = self.headers.get("X-Filename", "matrix.xlsx")
        if not name.lower().endswith(_ACCEPTED):
            self._json(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {"error": f"Choose an Excel workbook ({' or '.join(_ACCEPTED)}). Got {name!r}."},
            )
            return None
        return name, self.rfile.read(length)

    def _run(
        self,
        source: Path,
        settings: Mapping[str, Any],
        token: str,
        allow_fail: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        """One generation, reported exactly as the terminal reports it.

        The reviewer's answers arrive as ``--set``-shaped overrides and go
        through the same loader the command line uses, so an out-of-range value
        is refused by the schema here exactly as it would be there -- and the
        choice lands in the config digest, which is what puts it in Appendix A
        instead of in somebody's memory.
        """
        out = source.parent
        try:
            config = _configured(out, settings)
            result = generate(
                source,
                RunContext.build(
                    config,
                    out,
                    sheet=self.session.sheets.get(token),
                    option=self.session.options.get(token),
                    allow_fail=allow_fail,
                ),
            )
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
            # What produced this drawing, so a sheet in a review folder can be
            # traced back to the settings behind it. The digest covers every
            # resolved key; the override list is the short answer to "what was
            # changed?", which the digest alone cannot give.
            "digest": config.digest(),
            "overrides": [
                {"key": path, "source": source_name, "value": _display(config, path)}
                for path, source_name in sorted(config.provenance.items())
                if source_name != "builtin" and not path.endswith(".$comment")
            ],
            "downgraded": sorted(allow_fail),
            "failures": [
                {"id": r.gate_id, "title": r.title, "narrative": r.narrative}
                for r in result.validation.blocking
            ],
            "log": run_summary(result, config),
            "drawing": drawing,
            "files": [
                {"name": name, "label": _label_for(name, config)}
                for name in sorted(self.session.artifacts)
            ],
            "folder": str(out),
            "headline": (
                f"{counts.rooms} rooms across {counts.room_rows} rows, "
                f"{counts.corridors} corridors, {counts.sheets} sheet"
                f"{'s' if counts.sheets != 1 else ''}."
            ),
            "blocking": blocking,
            "review": len(result.model.open_items),
        }

    def _font(self, name: str) -> None:
        """One of the two packaged weights, by exact name."""
        if name not in _FONTS:
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"no such font")
            return
        data = (resources.files("pharma_layout.web") / name).read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", _MEDIA[".woff2"])
        self.send_header("Content-Length", str(len(data)))
        # Unlike an artifact, a font is identical on every run of every input,
        # so it is the one response worth letting the browser keep.
        self.send_header("Cache-Control", "public, max-age=604800, immutable")
        self.end_headers()
        self.wfile.write(data)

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


def _configured(out: Path, settings: Mapping[str, Any]) -> ResolvedConfig:
    """The configuration a set of answers resolves to.

    Shared by the run and by the live preview, deliberately: a preview that
    resolved its settings by any other route could disagree with the run it is
    a preview of, which is the one thing a preview must never do.

    The answers arrive as ``--set``-shaped overrides and go through the same
    loader the command line uses, so an out-of-range value is refused by the
    schema here exactly as it would be there -- and the choice lands in the
    config digest, which is what puts it in Appendix A instead of in somebody's
    memory.

    Which settings take capitals depends on the pack, so it is read from the
    pack rather than assumed, and applied here rather than trusted from the
    page: the page is one caller, not the only possible one, and a value that
    arrives some other way must not be stored differently from one that was
    typed.
    """
    packs, values = split_settings(settings, uppercase=uppercase_keys(load_config()))
    # Named rather than splatted: these are the loader's three pack parameters,
    # and spelling them out is what keeps the type checker able to tell that a
    # pack name reached the parameter it belongs to.
    return load_config(
        project_dir=out,
        set_overrides=tuple(f"{key}={_scalar(value)}" for key, value in sorted(values.items())),
        skin=packs.get("skin"),
        sharing_policy=packs.get("sharing_policy"),
        conformance=packs.get("conformance"),
    )


def _scalar(value: Any) -> str:
    """A setting as ``--set`` spells it.

    Booleans go over the wire as JSON ``true``/``false`` and the loader reads
    the lowercase spelling, so the one thing this has to get right is not
    handing it Python's ``True``.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _label_for(name: str, config: ResolvedConfig) -> str:
    """What a download chip calls a file, as against what the file is called.

    Those are two different things and the page needs both. `File2_Floor_Plan`
    is a drawing number, not a name a reader recognises, and the chip is read
    far more often than the filename is retyped. So the chip carries a label
    and the link still downloads under the real name -- the `.exact` rule keeps
    case off values a reader copies, and a label is not one of them.

    Derived from configuration rather than matched against a literal, because
    `output.file2_name` is a setting: a project that renames the drawing would
    otherwise get the label on whatever file happened to keep the old name.
    """
    known = {
        artifact_name(config, "file1", ".xlsx"): "Room register",
        artifact_name(config, "equipment", ".xlsx"): "Equipment register",
        artifact_name(config, "file3", ".docx"): "Schematic diagrams",
        artifact_name(config, "file4", ".docx"): "Area programme",
        artifact_name(config, "file2", ".svg"): "Floor plan",
        artifact_name(config, "model", ".json"): "Model",
        artifact_name(config, "validation", ".json"): "Validation",
    }
    return known.get(name, name)


def _chosen(payload: Mapping[str, Any], field_name: str) -> str:
    """One choice from a review request: the text sent, or empty for none.

    A non-string is not a choice. The page sends strings; anything else on the
    wire did not come from it, and coercing it with ``str()`` would turn a
    stray ``null`` into the four-character sheet name ``None``.
    """
    value = payload.get(field_name)
    return value if isinstance(value, str) else ""


def _display(config: ResolvedConfig, path: str) -> str:
    """One overridden value, as short text for the run report.

    Rendered rather than returned raw: the page prints it beside the key, and a
    nested mapping printed whole would bury the one value that changed.

    Not every provenance path is a value. A pack may record a *merge directive*
    -- ``sharing.criteria.$append`` is how the sterile-core policy adds its
    sixth criterion -- and asking the config for that key is asking for
    something that was never a leaf. It is still worth reporting, because it is
    a real change to what the run applied, so it is named as the operation it
    is rather than crashing the report that lists it.
    """
    leaf = path.rsplit(".", maxsplit=1)[-1]
    if leaf.startswith("$"):
        return f"{leaf[1:]}ed by the pack"
    raw = config.raw(path)
    if isinstance(raw, list | dict):
        return f"{len(raw)} entr{'y' if len(raw) == 1 else 'ies'}"
    return str(raw)


def _assumption(note: ProvenanceNote) -> dict[str, Any]:
    """One thing the input did not decide, as a question with its subjects.

    The rooms are carried, capped, and the overflow counted rather than
    dropped: a reviewer confirming a pressure gap wants to know it is thirteen
    rooms even when only the first eight are listed beside it.
    """
    shown = list(note.subjects[:8])
    return {
        "tag": note.tag.name,
        "spec": note.spec_ref,
        "text": note.text,
        "rooms": shown,
        "more": max(0, len(note.subjects) - len(shown)),
        "count": len(note.subjects),
    }


def _settings(config: ResolvedConfig) -> list[dict[str, Any]]:
    """Every offered control, grouped, as the page renders it."""
    return [
        {
            "title": group.title,
            "blurb": group.blurb,
            "ask": group.ask,
            "controls": [_control(c) for c in group.controls],
        }
        for group in controls(config)
    ]


def _presets() -> list[dict[str, Any]]:
    """The offered starting points, as the page renders them."""
    return [
        {"title": p.title, "blurb": p.blurb, "overrides": dict(p.overrides)} for p in presets()
    ]


def _coherence() -> list[dict[str, Any]]:
    """The pairs that cannot both hold, and the way out of each.

    The loader turns one of these into a refusal, because a config file has
    nobody to ask. The page can do better: it knows which control was just
    touched, so it moves the other one and says so. Both read this table, so
    what the page resolves is exactly what the loader would have refused.
    """
    return [
        {
            "code": rule.code,
            "forbidden": dict(rule.forbidden),
            "resolutions": dict(rule.resolutions),
            "because": rule.because,
        }
        for rule in RULES
    ]


def _control(control: Control) -> dict[str, Any]:
    return {
        "key": control.key,
        "label": control.label,
        "kind": control.kind,
        "value": _scalar(control.value) if control.kind != "flag" else bool(control.value),
        "choices": [{"value": v, "label": label} for v, label in control.choices],
        "min": control.minimum,
        "max": control.maximum,
        "description": control.description,
        "rationale": control.rationale,
        "spec": control.spec_ref,
        "tag": control.tag,
        # `builtin` is the page's cue that nobody has answered this yet; any
        # other layer names who did, which is worth showing beside the value.
        "source": control.source,
        "uppercase": control.uppercase,
    }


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


#: The page itself, kept as a file rather than a string literal. It is an asset,
#: not code: embedding several hundred lines of CSS and JavaScript in a Python
#: string means every brace is escaped, no editor highlights it, and the source
#: linter spends its time complaining about the length of a CSS rule. Read once
#: at import, so a request never touches the filesystem.
PAGE: Final = (resources.files("pharma_layout.web") / "index.html").read_text(encoding="utf-8")
