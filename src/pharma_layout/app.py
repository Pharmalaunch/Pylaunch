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

import datetime as dt
import json
import threading
import webbrowser
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any, Final
from urllib.parse import parse_qs

from pharma_layout import __version__
from pharma_layout.background import JobRunner
from pharma_layout.chain import ChainResult, Entry, chain_refusal, entry_of, run_chain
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
from pharma_layout.instructions.registry import slot
from pharma_layout.instructions.report import report_payload, slot_rows
from pharma_layout.instructions.store import InstructionStore
from pharma_layout.matrix.build import build as build_matrix
from pharma_layout.matrix.build import read_drugs
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.model.entities import ProvenanceNote
from pharma_layout.model.vendorjoin import BY_POSITION
from pharma_layout.naming import artifact_name, name_token
from pharma_layout.pipeline import RunContext, derive, extract, generate, normalize
from pharma_layout.report.bundle import bundle
from pharma_layout.stages.runner import (
    CACHE_NAME,
    EM1_NAME,
    EM2_NAME,
    VENDOR_LIST_NAME,
    RunOutcome,
    StageId,
    StageRequest,
    run_selected,
)
from pharma_layout.validate.gate import registry
from pharma_layout.vendor.clusters import cluster_of, clusters_in
from pharma_layout.vendor.escalate import Rung, fill_with_escalation
from pharma_layout.vendor.filler import (
    SEARCH_MARK,
    SEARCHING_TRANSPORTS,
    FillReport,
    Transport,
    anthropic_transport,
    claude_cli_transport,
    fill_cache,
    recommend_search,
    require_key,
)
from pharma_layout.vendor.keystore import KeyStatus, KeyStore
from pharma_layout.vendor.probe import KEY_ENV, Availability, probe_api, probe_cli
from pharma_layout.vendor.vendors import (
    VendorCache,
    demands_for,
    missing_contexts,
    scales_for,
)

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
    ".png": "image/png",
    ".json": "application/json",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
}
#: Workbook formats the ingest stage reads.
_ACCEPTED = (".xlsx", ".xlsm")
#: What a governing instruction script arrives as. Accepted on `/instruction`
#: and nowhere else: the workbook route stays as narrow as it was.
_ACCEPTED_SCRIPTS = (".docx", ".md")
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
    #: Where each upload's Step 2 workbook was written. Every input is
    #: normalised to one at prepare time -- a drugs list has no rooms to review
    #: until Steps 1 and 2 have run, and running them once here means the rest
    #: of the flow reads one shape rather than three.
    reviewable: dict[str, Path] = field(default_factory=dict)
    #: Which of the three shapes the person actually uploaded. Kept so the run
    #: can be given the original and report honestly what it had to do, rather
    #: than being handed the normalised file and claiming two stages were
    #: unnecessary when they were merely already done.
    entries: dict[str, str] = field(default_factory=dict)
    #: Whether the whole chain can run on this upload, or only the facility stage. A flat
    #: thirteen-column matrix draws a floor plan and cannot be combined, which
    #: is a real input rather than a broken one -- so the difference is recorded
    #: and shown, not turned into a refusal.
    chainable: dict[str, bool] = field(default_factory=dict)
    #: The vendor lookup cache each upload reads. Beside the workbook, so a
    #: second run over the same input finds the answers the first one bought.
    caches: dict[str, Path] = field(default_factory=dict)
    #: The API key for this run, if the page was given one. On the session
    #: rather than in a module global so a second server in the same process
    #: cannot inherit the first one's key, and never on a token: the key belongs
    #: to the person at the machine, not to one of their uploads.
    keys: KeyStore = field(default_factory=KeyStore)
    #: What the last completed run produced, by token, for the results panel.
    runs: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: The last run's artifacts grouped by the stage that wrote them, so a
    #: download can ask for a set rather than a name. An allow-list as much as a
    #: record, exactly as :attr:`artifacts` is: the page names a group, never a
    #: path, so nothing it sends can reach a file this run did not write.
    groups: dict[str, tuple[Path, ...]] = field(default_factory=dict)
    #: Guards the dictionaries above, and nothing else. Every critical section
    #: it covers is a few assignments long.
    #:
    #: **It is not the lock that serialises runs**, and the two used to be one.
    #: That conflation is what made a deadlock possible: a generation ran for
    #: minutes inside this lock, so the code recording its result could not take
    #: the lock it legitimately needed, and taking it anyway hung the request
    #: thread against itself -- ``threading.Lock`` is not reentrant. Splitting
    #: them by what they protect makes that unrepresentable rather than
    #: forbidden by a comment.
    lock: threading.Lock = field(default_factory=threading.Lock)
    #: Held for the length of one generation, so two runs cannot write the same
    #: output directory at once. Never held while :attr:`lock` is, which is the
    #: whole of the ordering rule -- and easy to keep, because nothing under it
    #: needs to hold both.
    running: threading.Lock = field(default_factory=threading.Lock)
    #: The one slow thing this server does. Off the request thread, because a
    #: browser gives up long before ninety-four lookups finish.
    jobs: JobRunner = field(default_factory=JobRunner)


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
        elif path == "/bundle":
            self._bundle(query)
        elif path == "/fill-status":
            self._fill_status(query)
        elif path == "/instructions":
            self._instructions()
        elif path == "/instruction-report":
            self._instruction_report(query)
        elif path.startswith("/font/"):
            self._font(path.removeprefix("/font/"))
        else:
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"not found")

    def do_POST(self) -> None:
        handler = _POST_ROUTES.get(self.path)
        if handler is None:
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"not found")
            return
        handler(self)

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
        # Under the lock: several dicts have to move together. `ThreadingHTTPServer`
        # serves concurrently, and a second upload interleaving here would leave
        # the new workbook registered against the previous one's sheet and
        # option -- a choice nobody made, applied to a file nobody picked it for.
        with self.session.lock:
            self.session.uploads[token] = source
            self.session.options.pop(token, None)
            self.session.sheets.pop(token, None)
            self.session.reviewable.pop(token, None)
            self.session.runs.pop(token, None)
            self.session.caches[token] = out / CACHE_NAME

        try:
            entry = entry_of(source)
            reviewable, chainable = _normalised(source, entry, out)
            config = load_config(project_dir=source.parent)
            stacked = options_in(reviewable, config)
        except PharmaLayoutError as exc:
            self._json(HTTPStatus.OK, {"ok": False, "error": exc.render()})
            return

        with self.session.lock:
            self.session.reviewable[token] = reviewable
            self.session.entries[token] = entry.value
            self.session.chainable[token] = chainable
        source = reviewable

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
                    # Which of the three shapes was dropped, so the chooser can
                    # word itself for what actually happened. A drugs list has
                    # been expanded into a matrix by the time this is asked, and
                    # a screen that talked about "this workbook" to somebody who
                    # supplied a drugs list was describing a file they never made.
                    "entry": self.session.entries.get(token, Entry.COMBINED.value),
                    "options": [
                        {"value": o.value, "rows": o.rows, "character": o.character}
                        for o in stacked
                    ],
                    "sheets": self._sheet_list(source, config, None),
                    # The counts travel with the upload as well as with the
                    # review, because the vendor-list-only run never asks for a
                    # review: its settings are all about rooms it is not
                    # building. Without this the one section the cache feeds
                    # would be the one section that could not see it.
                    "lookup": _lookup_state(source, self.session.caches[token]),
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
        source = self.session.reviewable.get(token)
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
                    # Which of the three shapes was dropped, so the chooser can
                    # word itself for what actually happened. A drugs list has
                    # been expanded into a matrix by the time this is asked, and
                    # a screen that talked about "this workbook" to somebody who
                    # supplied a drugs list was describing a file they never made.
                    "entry": self.session.entries.get(token, Entry.COMBINED.value),
                    "options": [
                        {"value": o.value, "rows": o.rows, "character": o.character}
                        for o in stacked
                    ],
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
            config = _configured(
                source.parent,
                settings or {},
                instruction_revision=self._store().stamp("step-5"),
            )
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
            answer["entry"] = self.session.entries.get(token, Entry.COMBINED.value)
            cache = self.session.caches.get(token)
            answer["lookup"] = (
                _lookup_state(source, cache) if cache is not None else {"readable": False}
            )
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
        # The Step 2 workbook, not the upload. Everything this handler and
        # `_run` do with it -- resolving the output directory, reading the tier,
        # and the facility stage's own ingest -- needs a workbook a matrix reader can open,
        # and a drugs list is not one. The chain is separately handed the
        # original, so it still reports which stages it genuinely ran.
        source = self.session.reviewable.get(token)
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

        # Which of the three groups to run. Absent means all six stages, which
        # is what the page has always asked for and what a first run wants;
        # naming a subset is the page asking for the same thing the command
        # line's --only does, and reaches the same runner.
        chosen, complaint = _selected_stages(payload.get("stages"))
        if complaint:
            self._json(HTTPStatus.BAD_REQUEST, {"error": complaint})
            return

        # `running`, not `lock`: this is held for the length of a generation so
        # two of them cannot write one output directory, and `_run` records its
        # result under `lock` while it is held.
        with self.session.running:
            answer = (
                self._run_stages(source, settings, token, chosen)
                if chosen is not None
                else self._run(source, settings, token, tuple(allow))
            )
            self._json(HTTPStatus.OK, answer)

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

    # ------------------------------------------------- the instruction library

    def _store(self) -> InstructionStore:
        """Where this session's bound revisions live, beside its runs."""
        return InstructionStore(self.session.root)

    def _instructions(self) -> None:
        """The six slots and what governs each, for the fourth pane."""
        self._json(
            HTTPStatus.OK,
            {
                "slots": list(slot_rows(self._store())),
                "root": str(self._store().base),
            },
        )

    def _instruction_report(self, query: str) -> None:
        """What one slot's bound revision covers, contradicts and leaves uncited."""
        slot_id = parse_qs(query).get("slot", [""])[0]
        try:
            payload = report_payload(self._store(), slot_id, _PACKAGE_ROOT)
        except KeyError:
            self._json(HTTPStatus.NOT_FOUND, {"error": f"{slot_id!r} is not one of the six."})
            return
        self._json(HTTPStatus.OK, payload.as_dict())

    def _instruction(self) -> None:
        """Bind an uploaded script to a slot.

        Refused while a run holds the lock. A rebind mid-run would leave the run
        recording a revision it did not execute under, which is worse than
        making somebody wait: the whole point of recording it is that it is true.
        """
        slot_id = self.headers.get("X-Slot", "")
        try:
            slot(slot_id)
        except KeyError:
            self._json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"{slot_id!r} is not one of the six instruction slots."},
            )
            return

        upload = self._upload(
            accepted=_ACCEPTED_SCRIPTS,
            default_name="instruction.docx",
            described="an instruction script",
        )
        if upload is None:
            return
        name, data = upload

        if not self.session.running.acquire(blocking=False):
            self._json(
                HTTPStatus.CONFLICT,
                {
                    "error": "A run is in progress. The instruction it records has to be the "
                    "one it ran under, so binding waits until it finishes."
                },
            )
            return
        try:
            record = self._store().bind(
                slot_id, data, filename=name, at=dt.datetime.now(tz=dt.UTC)
            )
        except PharmaLayoutError as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": exc.message, "code": exc.code})
            return
        finally:
            self.session.running.release()

        self._json(
            HTTPStatus.OK,
            {
                "bound": record.summary(),
                "report": report_payload(self._store(), slot_id, _PACKAGE_ROOT).as_dict(),
            },
        )

    def _upload(
        self,
        *,
        accepted: tuple[str, ...] = _ACCEPTED,
        default_name: str = "matrix.xlsx",
        described: str = "an Excel workbook",
    ) -> tuple[str, bytes] | None:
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
        name = self.headers.get("X-Filename", default_name)
        if not name.lower().endswith(accepted):
            self._json(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {"error": f"Choose {described} ({' or '.join(accepted)}). Got {name!r}."},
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
        """One whole chain, reported exactly as the terminal reports it.

        The reviewer's answers arrive as ``--set``-shaped overrides and go
        through the same loader the command line uses, so an out-of-range value
        is refused by the schema here exactly as it would be there -- and the
        choice lands in the config digest, which is what puts it in Appendix A
        instead of in somebody's memory.

        The run is given the file the person uploaded, not the Step 2 workbook
        prepared from it, so :func:`~pharma_layout.chain.run_chain` reports
        which stages it genuinely had to run. Redoing Steps 1 and 2 costs
        little and is deterministic, so the workbook it rebuilds is the same
        one the review was read from, byte for byte.

        ``allow_fail`` is accepted and forwarded only on the facility-only path.
        Downgrading a gate is a facility-only affordance, and the chain runs three
        sweeps -- silently applying a facility-only downgrade to the planning and SOP
        gates would be a decision nobody made.
        """
        out = source.parent
        if not self.session.chainable.get(token, True):
            return self._run_facility(source, settings, token, allow_fail)

        original = self.session.uploads.get(token, source)
        try:
            config = _configured(out, settings, instruction_revision=self._store().stamp("step-5"))
            result = run_chain(
                original,
                config,
                out,
                option=self.session.options.get(token) or _sole_option(source, config),
                cache=self.session.caches.get(token),
            )
        except PharmaLayoutError as exc:
            # The error classes already carry a remediation written for a
            # person. Rendering it whole is more use than a status code.
            return {"ok": False, "error": exc.render()}

        self.session.artifacts = {p.name: p for p in result.artifacts if p.suffix in _MEDIA}
        drawing = next((p.name for p in result.artifacts if p.suffix == ".svg"), None)
        groups = _grouped(result)
        with self.session.lock:
            self.session.groups = groups
        answer = {
            "ok": result.passed,
            # What produced these documents, so a folder in a review can be
            # traced back to the settings behind it. The digest covers every
            # resolved key; the override list is the short answer to "what was
            # changed?", which the digest alone cannot give.
            "digest": config.digest(),
            "overrides": [
                {"key": path, "source": source_name, "value": _display(config, path)}
                for path, source_name in sorted(config.provenance.items())
                if source_name != "builtin" and not path.endswith(".$comment")
            ],
            "not_downgraded": sorted(allow_fail),
            "entry": result.entry.value,
            "option": result.option,
            "stages": [
                {
                    "stage": report.stage.value,
                    "skipped": report.skipped,
                    "headline": report.headline,
                    "files": [p.name for p in report.artifacts],
                }
                for report in result.reports
            ],
            "groups": [
                dict(panel, files=[
                    {"name": name, "label": _label_for(name, config)}
                    for name in panel["files"]
                ])
                for panel in _group_panel(result, groups)
            ],
            "drawing": drawing,
            "files": [
                {"name": name, "label": _label_for(name, config)}
                for name in sorted(self.session.artifacts)
            ],
            "folder": str(out),
            "headline": _headline(result),
            "blocking": sorted(set(result.blocking)),
            "unanswered": len(result.unanswered),
        }
        with self.session.lock:
            self.session.runs[token] = answer
        return answer

    def _run_stages(
        self,
        source: Path,
        settings: Mapping[str, Any],
        token: str,
        chosen: frozenset[StageId],
    ) -> dict[str, Any]:
        """Only the groups asked for, resolving the rest from the output folder.

        The workflow this exists for: change one section, re-run that section,
        leave the others alone. A group running without its predecessor finds
        that predecessor's *file* -- written by an earlier run into the same
        folder -- which is the same four-rung ladder the command line uses, and
        the reason this reaches ``run_selected`` rather than a second
        implementation of it.

        Nothing is skipped silently. Where a stage relied on a file that has
        changed since the outputs beside it were built, the manifest says so and
        it is reported here, because the whole hazard of running one group at a
        time is the one you did not re-run.
        """
        out = source.parent
        original = self.session.uploads.get(token, source)
        try:
            config = _configured(out, settings, instruction_revision=self._store().stamp("step-5"))
        except PharmaLayoutError as exc:
            return {"ok": False, "error": exc.render()}

        # The tier is the facility's question and nobody else's: it decides the
        # machine at every operation and therefore every coordinate on the
        # drawing. The matrix and the vendor list are written for all three, so
        # asking before either of those runs would be asking for a decision
        # neither needs. Asked here, at the point the stage that needs it is
        # about to run, rather than up front where it reads as a toll on the
        # whole page.
        chosen_option = self.session.options.get(token) or _sole_option(source, config)
        if StageId.FACILITY in chosen and not chosen_option:
            stacked = options_in(source, config, sheet=self.session.sheets.get(token))
            return {
                "ok": False,
                "needs_option": True,
                "entry": self.session.entries.get(token, Entry.COMBINED.value),
                "options": [
                    {"value": o.value, "rows": o.rows, "character": o.character} for o in stacked
                ],
            }

        try:
            outcome = run_selected(
                chosen,
                StageRequest(
                    source=original,
                    option=chosen_option,
                    cache=self.session.caches.get(token),
                ),
                out,
                config,
            )
        except PharmaLayoutError as exc:
            return {"ok": False, "error": exc.render()}

        artifacts = list(outcome.artifacts)
        self.session.artifacts = {p.name: p for p in artifacts if p.suffix in _MEDIA}
        groups = _grouped_stages(outcome)
        with self.session.lock:
            self.session.groups = groups

        blocking = sorted(set(outcome.facility.blocking)) if outcome.facility else []
        answer = {
            "ok": not blocking,
            "partial": True,
            "ran": [stage.value for stage in outcome.ran],
            "digest": config.digest(),
            "overrides": [
                {"key": path, "source": source_name, "value": _display(config, path)}
                for path, source_name in sorted(config.provenance.items())
                if source_name != "builtin" and not path.endswith(".$comment")
            ],
            "not_downgraded": [],
            "entry": self.session.entries.get(token, "combined"),
            "option": self.session.options.get(token) or "",
            "stages": _stage_rows(outcome),
            "groups": [
                dict(panel, files=[
                    {"name": name, "label": _label_for(name, config)}
                    for name in panel["files"]
                ])
                for panel in _stage_panel(outcome, groups)
            ],
            # Every file this run touched, not only the ones it wrote: a person
            # re-running one group still wants the drawing from the last one.
            "drawing": next((p.name for p in artifacts if p.suffix == ".svg"), None),
            "files": [
                {"name": name, "label": _label_for(name, config)}
                for name in sorted(self.session.artifacts)
            ],
            "folder": str(out),
            "headline": _stage_headline(outcome),
            "stale": [entry.message for entry in outcome.stale],
            "join_route": outcome.facility.join_route if outcome.facility else "",
            "join_route_note": _join_route_note(
                outcome.facility.join_route if outcome.facility else ""
            ),
            "blocking": blocking,
            "unanswered": len(outcome.vendor.unanswered) if outcome.vendor else 0,
        }
        with self.session.lock:
            self.session.runs[token] = answer
        return answer

    def _run_facility(
        self,
        source: Path,
        settings: Mapping[str, Any],
        token: str,
        allow_fail: tuple[str, ...],
    ) -> dict[str, Any]:
        """The facility stage alone, for an input the chain's earlier stages cannot read.

        A flat matrix draws a floor plan and always has. Step 2 refuses it for
        a reason that is about grouping rather than about drawing -- no Option
        column means no tiers to group within -- so the answer here is the four
        facility files and an honest statement that the rest was not attempted.
        Taking away a drawing somebody could have had would be the worse trade.
        """
        out = source.parent
        try:
            config = _configured(out, settings, instruction_revision=self._store().stamp("step-5"))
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
            return {"ok": False, "error": exc.render()}

        self.session.artifacts = {p.name: p for p in result.artifacts if p.suffix in _MEDIA}
        counts = result.model.counts
        blocking = [r.gate_id for r in result.validation.blocking]
        with self.session.lock:
            self.session.runs[token] = {"facility_only": True}
        return {
            "ok": not blocking,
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
            "drawing": next((p.name for p in result.artifacts if p.suffix == ".svg"), None),
            "files": [
                {"name": name, "label": _label_for(name, config)}
                for name in sorted(self.session.artifacts)
            ],
            "folder": str(out),
            "facility_only": True,
            "headline": (
                f"{counts.rooms} rooms across {counts.room_rows} rows, "
                f"{counts.corridors} corridors, {counts.sheets} sheet"
                f"{'s' if counts.sheets != 1 else ''}."
            ),
            "blocking": blocking,
            "review": len(result.model.open_items),
        }

    # ------------------------------------------------------- the vendor lookup

    def _routes(self) -> None:
        """Which lookup routes this machine has, and what to do about the rest.

        Answered before anything is filled. The two ways a route fails have two
        different remedies, and finding that out on the ninety-fourth context
        has already wasted the afternoon.
        """
        payload = self._payload()
        if payload is None:
            return
        held = self.session.keys.status()
        statuses = (
            probe_cli(verify=bool(payload.get("verify"))),
            probe_api(key_env=KEY_ENV, source=held.source, can_ask=True),
        )
        # Decided here rather than on the page, from the cache on disk. The page
        # shows it pre-set with its reason and can turn it off; what it must not
        # do is work the answer out for itself, which would be a second opinion
        # about a file only the server can read.
        cache = self.session.caches.get(str(payload.get("token", "")))
        advice = (
            recommend_search(cache, refresh=bool(payload.get("refresh")))
            if cache is not None
            else None
        )
        self._json(
            HTTPStatus.OK,
            {
                "ok": True,
                "search": None if advice is None else {
                    "recommended": advice.use,
                    "reason": advice.reason,
                },
                "key": _key_json(held),
                "routes": [
                    {
                        "route": status.route,
                        "availability": status.availability.value,
                        "usable": status.usable,
                        "detail": status.detail,
                        "remedy": status.remedy,
                        "version": status.version,
                        "can_search": status.route in SEARCHING_TRANSPORTS,
                    }
                    for status in statuses
                ],
            },
        )

    def _api_key(self) -> None:
        """Take the API key the page was given, or clear the one it holds.

        A POST body rather than a query string: a URL reaches the server log,
        the browser's history and the referer header, and none of those is a
        place for a key. The body reaches this process and no other, because
        the server binds the loopback address.

        Nothing is written to the output directory, and nothing is written
        anywhere at all unless ``remember`` asks -- in which case it is handed
        to the operating system's own store rather than to a file this program
        could open by itself. The reply says whether a key is held and where it
        came from, and never what it is.
        """
        payload = self._payload()
        if payload is None:
            return
        self.session.keys.accept(
            str(payload.get("key", "")), remember=bool(payload.get("remember"))
        )
        self._json(HTTPStatus.OK, {"ok": True, "key": _key_json(self.session.keys.status())})

    def _fill(self) -> None:
        """Start answering the contexts the cache does not hold.

        Off the request thread: a browser gives up long before ninety-four
        lookups finish. The page polls ``/fill-status`` and shows the count.

        **Re-quoting is offered, and it is not the default.** ``refresh``
        replaces answers already held, which changes prices, machine counts,
        room sizes and every coordinate on the drawing -- a package built after
        one is not the package built before it. That is a real thing to want: a
        cache filled months ago holds months-old prices, and nothing else can
        move them. So it is available and it is deliberate. The page arms the
        button before it fires, the same way Generate does, and what comes back
        says how many answers were replaced rather than how many were added.
        """
        payload = self._payload()
        if payload is None:
            return
        token = str(payload.get("token", ""))
        source = self.session.reviewable.get(token)
        cache = self.session.caches.get(token)
        if source is None or cache is None or not source.is_file():
            self._json(
                HTTPStatus.BAD_REQUEST,
                {"error": "That upload is no longer available. Choose the workbook again."},
            )
            return

        route = str(payload.get("route", "cli"))
        status = probe_cli() if route == "cli" else probe_api(key_env=KEY_ENV)
        if status.availability is Availability.ABSENT:
            self._json(HTTPStatus.OK, {"ok": False, "error": f"{status.detail} {status.remedy}"})
            return

        # PRESENT is as far as the probe goes for a route the page could still
        # be given a key for, so readiness is checked here rather than inferred
        # from availability. Said as a sentence: `require_key` raising in the
        # handler would be a 500 against a page that did nothing wrong.
        key = self.session.keys.resolve()
        if route == "api" and not key:
            self._json(
                HTTPStatus.OK,
                {"ok": False, "error": "No API key yet. Enter one above, or choose "
                 "the Claude Code route, which needs none."},
            )
            return

        refresh = bool(payload.get("refresh"))
        # The page sends what the person chose. Where it sends nothing -- a
        # caller that did not ask -- the recommendation decides, so the default
        # is the considered answer rather than the cheap one.
        advice = recommend_search(cache, refresh=refresh)
        search = advice.use if payload.get("search") is None else bool(payload["search"])
        try:
            plant = read_plant(source)
            # A refresh asks every cluster, not only the unanswered ones: that
            # is the whole difference between topping a cache up and re-quoting
            # it, and asking a subset would leave the cache half old and half
            # new with nothing recording which was which.
            clusters = (
                [cluster_of(members[0]) for members in clusters_in(plant).values()]
                if refresh
                else missing_contexts(plant, _cache_of(cache))
            )
        except PharmaLayoutError as exc:
            self._json(HTTPStatus.OK, {"ok": False, "error": exc.render()})
            return
        if not clusters:
            self._json(HTTPStatus.OK, {"ok": True, "started": False, "pending": 0})
            return

        verb = "re-quoting" if refresh else "answering"
        started_label = f"{verb} {len(clusters)} vendor cluster(s)"
        if route == "cli":
            ladder = _cli_ladder(search=search and route in SEARCHING_TRANSPORTS)
            config_for_audit = load_config(project_dir=source.parent)

            def cli_work(report: Callable[[int, int], None]) -> object:
                # `relabel` reaches the JobRunner directly: the two-argument
                # `report` handed to us is fixed on `(done, total)` and there
                # is no third slot for the sentence a page shows above the
                # bar. The ladder's own callback threads through to that.
                return fill_with_escalation(
                    clusters,
                    cache,
                    ladder,
                    source=plant,
                    config=config_for_audit,
                    refresh=refresh,
                    label=lambda text: self.session.jobs.relabel(token, text),
                    progress=report,
                )

            started, why = self.session.jobs.start(
                token, started_label, cli_work, total=len(clusters),
            )
        else:
            transport, named = _transport_for(
                route,
                search=search and route in SEARCHING_TRANSPORTS,
                key=key,
            )
            started, why = self.session.jobs.start(
                token,
                started_label,
                lambda report: fill_cache(
                    clusters,
                    cache,
                    transport,
                    model_name=named,
                    scales=scales_for(plant),
                    demands=demands_for(plant),
                    refresh=refresh,
                    progress=report,
                ),
                total=len(clusters),
            )
        self._json(
            HTTPStatus.OK,
            {
                "ok": started,
                "started": started,
                "pending": len(clusters),
                "refresh": refresh,
                "search": search,
                "error": why,
            },
        )

    def _fill_status(self, query: str) -> None:
        """The latest snapshot of one token's fill. Polled, never pushed."""
        token = parse_qs(query).get("token", [""])[0]
        progress = self.session.jobs.progress(token)
        outcome = progress.outcome
        self._json(
            HTTPStatus.OK,
            {
                "ok": True,
                "running": progress.running,
                "finished": progress.finished,
                "done": progress.done,
                "total": progress.total,
                "label": progress.label,
                "error": progress.error,
                "failed": len(outcome.failed) if isinstance(outcome, FillReport) else 0,
            },
        )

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

    def _bundle(self, query: str) -> None:
        """One group as a single archive.

        Twelve planning documents fetched one chip at a time is twelve clicks
        and a Downloads folder nobody can tell apart afterwards. They are one
        deliverable and arrive as one file.

        The page names a *group*, never a path. Groups are recorded by the run
        that wrote them, so nothing the page can send reaches a file this run
        did not produce -- the same allow-list the single-artifact route uses,
        for the same reason.
        """
        key = parse_qs(query).get("group", [""])[0]
        with self.session.lock:
            files = self.session.groups.get(key)
        if not files:
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"no such group")
            return
        try:
            payload = bundle(files)
            config = load_config(project_dir=files[0].parent)
        except PharmaLayoutError as exc:
            self._send(HTTPStatus.CONFLICT, "text/plain; charset=utf-8", exc.render().encode())
            return
        self._send(
            HTTPStatus.OK, "application/zip", payload, filename=_bundle_name(key, config)
        )

    # ------------------------------------------------------------------ output

    def _send(
        self,
        status: HTTPStatus,
        content_type: str,
        body: bytes,
        *,
        filename: str = "",
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if filename:
            # Named on the way out, so the browser saves it as the deliverable
            # rather than as the query string that fetched it. Quoted because
            # the project stem may carry a space or a bracket.
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        self._send(status, "application/json", json.dumps(payload).encode("utf-8"))

    def log_message(self, format: str, *args: Any) -> None:
        """Silence the per-request access log; the page is the interface."""


#: The POST routes, by path. A table rather than an if-chain for the reason the
#: command registry is one: the set grows, and a route with a handler but no
#: entry here would be dead code nobody notices.
_POST_ROUTES: Final[dict[str, Callable[[_Handler], None]]] = {
    "/prepare": _Handler._prepare,
    "/review": _Handler._choose,
    "/save-config": _Handler._save_config,
    "/routes": _Handler._routes,
    "/api-key": _Handler._api_key,
    "/fill": _Handler._fill,
    "/run": _Handler._generate,
    "/instruction": _Handler._instruction,
}


def _normalised(source: Path, entry: Entry, out: Path) -> tuple[Path, bool]:
    """The workbook the review reads, and whether the whole chain can run on it.

    A drugs list has no rooms to review until Steps 1 and 2 have run, so they
    run here -- both are pure transforms, cost a moment, and write nothing
    anybody has to look at. Everything downstream then reads one shape.

    **Not every matrix can feed the chain, and that is not an error.** A flat
    thirteen-column sheet draws a floor plan and cannot be combined. Whether the
    rest is reachable is :func:`~pharma_layout.chain.chain_refusal`'s question,
    not this module's: enumerating the stages that can refuse is how the first
    version got it wrong, asking only Step 2 and letting a workbook with no
    Equipment Function through to a stage that could not key it.

    Refusing the upload outright would take away a drawing somebody could have
    had; running the chain anyway would fail two stages in, having already
    written half a package. So the answer is both files and an honest label.

    The run itself is still given the original file. What is written here is
    what it will rebuild, byte for byte, both stages being deterministic; these
    exist so the review has something to read, not so the run can skip work it
    should be reporting.
    """
    matrix = source
    if entry is Entry.DRUGS:
        matrix = write_matrix(build_matrix(read_drugs(source)), out / EM1_NAME)
    if chain_refusal(matrix):
        return matrix, False
    if entry is Entry.COMBINED:
        return source, True
    rules = load_config(project_dir=source.parent).mapping("gmp_normalisation")
    return write_release(combine(matrix), out / EM2_NAME, rules=rules).path, True


def _cache_of(path: Path) -> VendorCache:
    """The cache at ``path``, or an empty one where nothing has been written."""
    return VendorCache.load(path) if path.is_file() else VendorCache()


def _lookup_state(source: Path, cache_path: Path) -> dict[str, Any]:
    """How many vendor contexts this input asks, and how many are answered.

    Shown on the review screen so the fill is a known quantity before anybody
    starts it. A page that said only "filling..." would leave somebody unable to
    tell a long job from a stuck one.
    """
    try:
        plant = read_plant(source)
        total = len(clusters_in(plant))
        pending = len(missing_contexts(plant, _cache_of(cache_path)))
    except PharmaLayoutError:
        # A workbook the combiner refuses is a workbook the review is about to
        # refuse too, with a better message. Reporting nothing here lets that
        # happen rather than pre-empting it with a worse one.
        return {"total": 0, "answered": 0, "pending": 0, "readable": False}
    return {
        "total": total,
        "answered": total - pending,
        "pending": pending,
        "readable": True,
        "cache": str(cache_path),
    }


def _key_json(status: KeyStatus) -> dict[str, Any]:
    """What the page may be told about the key. Whether and whence, never what.

    One function because two handlers send it, and a second spelling would be a
    second decision about which fields are safe to put on the wire.
    """
    return {
        "held": status.held,
        "source": status.source,
        "can_remember": status.can_remember,
        "remembered": status.remembered,
    }


#: The escalation ladder for the CLI route. Cheap first, expensive last.
#:
#: Haiku answers most clusters correctly and costs a small fraction of what
#: Sonnet or Opus do. The audit inside `fill_with_escalation` catches the
#: handful whose rate would trigger `limits.max_equipment_qty_per_row`, and
#: only those clusters pay the stronger rung -- so a 111-cluster em2 with six
#: hard rows is roughly a hundred-cluster Haiku run plus a six-cluster Opus
#: retry, not a hundred-and-eleven-cluster Opus run.
#:
#: Sonnet sits in the middle deliberately: on the tracked em2 Sonnet refused
#: the same prompt Haiku answered ("I don't have live web access..."), so it
#: is unreliable for this workload without search. Kept here as the second
#: rung anyway -- if Haiku fills but audits ask for a stronger model, Sonnet
#: is worth trying before Opus, and its per-call cost is a third of Opus's.
_CLI_LADDER_MODELS: Final[tuple[str, ...]] = (
    "claude-haiku-4-5-20251001",
    "claude-sonnet-5",
    "claude-opus-5",
)


def _cli_ladder(*, search: bool = False) -> list[Rung]:
    """The `Rung`s a CLI fill escalates through, in order.

    Each rung's transport is a factory rather than a live transport so the
    unused rungs (the common case: Haiku answers, Sonnet and Opus never run)
    cost nothing. Every rung passes ``search`` through unchanged, so an
    escalation started with web-search on stays with it on.
    """
    def _make(model: str) -> Callable[[], Transport]:
        return lambda: claude_cli_transport(model=model, search=search)

    return [
        Rung(
            label=(
                f"claude-code-cli {model} ({SEARCH_MARK})" if search
                else f"claude-code-cli {model}"
            ),
            transport=_make(model),
        )
        for model in _CLI_LADDER_MODELS
    ]


def _transport_for(
    route: str, *, search: bool = False, key: str | None = None
) -> tuple[Transport, str]:
    """The route a fill answers over, and the stamp its entries carry.

    The stamp is what lets a reviewer tell a model estimate from a hand-entered
    quote months later, so it names the route, the model and whether the answer
    was looked up -- the last of which :func:`recommend_search` reads back, so a
    top-up can match the cache it is topping up.
    """
    if route == "api":
        return anthropic_transport(_API_MODEL, require_key(key, KEY_ENV)), _API_MODEL
    stamp = f"claude-code-cli ({SEARCH_MARK})" if search else "claude-code-cli"
    return claude_cli_transport(search=search), stamp


def _sole_option(source: Path, config: ResolvedConfig) -> str:
    """The tier, where the workbook stacks exactly one.

    The chain requires an option because a package written against the wrong
    tier describes equipment the plant does not have. A single-option workbook
    has no choice to make, so none is asked for -- and a stacked one has already
    been asked about two screens earlier.
    """
    stacked = options_in(source, config)
    return stacked[0].value if len(stacked) == 1 else ""


#: How the six stages read as deliverables. Twenty-seven chips in one list is a
#: wall; these are the five things a person came for, and each is downloadable
#: whole. Keyed by :class:`~pharma_layout.chain.Stage` value so the grouping
#: follows the chain's own report rather than a second opinion about which file
#: came from where -- the order is the chain's, which is also the order they are
#: read in.
_GROUPS: Final[tuple[tuple[str, str, tuple[str, ...]], ...]] = (
    ("inputs", "Equipment matrix", ("matrix", "combine")),
    ("vendors", "Vendor data", ("vendors",)),
    ("facility", "The facility", ("generate",)),
    ("planning", "Planning documents", ("plan",)),
    ("sop", "SOP set", ("sop",)),
)


def _grouped(result: ChainResult) -> dict[str, tuple[Path, ...]]:
    """The run's artifacts by deliverable, in the order they are read.

    One pass and one answer: the panel and the download allow-list are both
    derived from this, so a group the page can see is exactly a group the
    server will serve, and neither can grow an entry the other lacks.

    A group with nothing in it is left out rather than kept empty: a heading
    over no files reads as something that failed, and a stage the input stood
    past did not fail. ``all`` is every artifact, for the one-click case.
    """
    by_stage = {report.stage.value: report for report in result.reports}
    groups = {
        key: tuple(
            path for stage in stages if stage in by_stage for path in by_stage[stage].artifacts
        )
        for key, _title, stages in _GROUPS
    }
    kept = {key: files for key, files in groups.items() if files}
    if kept:
        kept["all"] = tuple(result.artifacts)
    return kept


def _selected_stages(raw: Any) -> tuple[frozenset[StageId] | None, str]:
    """The stages a request named, or ``None`` for the whole chain.

    ``None`` and "all three" are different answers here for the same reason
    they are on the command line: a bare run is every stage including the
    planning and SOP sets, and naming the three groups explicitly is those
    three and nothing after them.
    """
    if raw is None:
        return None, ""
    if not isinstance(raw, list) or not all(isinstance(name, str) for name in raw):
        return None, "The stage list was not a list of names."
    known = {stage.value: stage for stage in StageId}
    strange = sorted({name for name in raw if name not in known})
    if strange:
        return None, (
            f"No such stage: {', '.join(strange)}. Choose from {', '.join(sorted(known))}."
        )
    return frozenset(known[name] for name in raw), ""


#: Which page group each of the three runnable stages fills. The same keys and
#: titles as :data:`_GROUPS`, so a partial run's panel and a whole run's panel
#: are the same panel with fewer headings rather than a second design.
_STAGE_GROUPS: Final[tuple[tuple[StageId, str, str], ...]] = (
    (StageId.MATRIX, "inputs", "Equipment matrix"),
    (StageId.VENDOR, "vendors", "Vendor data"),
    (StageId.FACILITY, "facility", "The facility"),
)


def _stage_results(outcome: RunOutcome) -> dict[StageId, Any]:
    return {
        stage: result
        for stage, result in (
            (StageId.MATRIX, outcome.matrix),
            (StageId.VENDOR, outcome.vendor),
            (StageId.FACILITY, outcome.facility),
        )
        if result is not None
    }


def _stage_rows(outcome: RunOutcome) -> list[dict[str, Any]]:
    """The three groups as the page's stage table reads them.

    A group that was not selected is listed as skipped rather than omitted, so
    the table answers "what did this run do" including the parts it left alone
    -- which is the question somebody re-running one group is actually asking.
    """
    ran = _stage_results(outcome)
    rows: list[dict[str, Any]] = []
    for stage, _key, title in _STAGE_GROUPS:
        result = ran.get(stage)
        if result is None:
            rows.append({
                "stage": stage.value,
                "skipped": True,
                "headline": "not selected; its files were left as they were",
                "files": [],
            })
            continue
        rows.append({
            "stage": stage.value,
            "skipped": False,
            "headline": _stage_note(stage, result),
            "files": [p.name for p in result.artifacts],
        })
        del title
    return rows


def _stage_note(stage: StageId, result: Any) -> str:
    """One line a person can read about what a group produced."""
    if stage is StageId.MATRIX:
        return f"{result.processed} record(s) into {result.groups} group(s)"
    if stage is StageId.VENDOR:
        return f"{result.rows} row(s), {result.answered} with a vendor model"
    return f"{result.rooms} room(s), {result.corridors} corridor(s)"


def _grouped_stages(outcome: RunOutcome) -> dict[str, tuple[Path, ...]]:
    """A partial run's artifacts by deliverable, keyed as the whole run keys them."""
    ran = _stage_results(outcome)
    kept = {
        key: tuple(ran[stage].artifacts)
        for stage, key, _title in _STAGE_GROUPS
        if stage in ran and ran[stage].artifacts
    }
    if kept:
        kept["all"] = tuple(outcome.artifacts)
    return kept


def _stage_panel(
    outcome: RunOutcome, groups: Mapping[str, tuple[Path, ...]]
) -> list[dict[str, Any]]:
    ran = _stage_results(outcome)
    return [
        {
            "key": key,
            "title": title,
            "count": len(groups[key]),
            "files": [p.name for p in groups[key]],
            "note": _stage_note(stage, ran[stage]),
        }
        for stage, key, title in _STAGE_GROUPS
        if key in groups and stage in ran
    ]


def _stage_headline(outcome: RunOutcome) -> str:
    ran = [stage.value for stage in outcome.ran]
    if not ran:
        return "No stage was selected, so nothing was rebuilt."
    written = len(outcome.artifacts)
    return f"{', '.join(ran)} rebuilt {written} file(s); everything else was left as it was."


def _join_route_note(route: str) -> str:
    """How the Vendor List reached the matrix, for a reader of the page.

    The spec asks the run to report which route resolved the join, so that "it
    matched positionally" is a stated fact rather than an assumption. The
    terminal says it; this is the other front end, and the person it was built
    for never opens a terminal.

    Written here rather than in the page because the two route names are
    Python's -- ``model.vendorjoin`` owns them -- and a page comparing against
    its own copy of one would keep describing whichever route was renamed.
    Empty where the run had no Vendor List: nothing was matched, and naming a
    route would state a fact this run does not have.
    """
    if not route:
        return ""
    if route == BY_POSITION:
        return (
            "The vendor list was matched to the matrix by row order, cross-checked "
            "against the four fields Step 3 copies onto every row."
        )
    return f"The vendor list was matched to the matrix by the {route} each row carries."


def _group_panel(
    result: ChainResult, groups: Mapping[str, tuple[Path, ...]]
) -> list[dict[str, Any]]:
    """The same groups, as the page needs to render them."""
    by_stage = {report.stage.value: report for report in result.reports}
    return [
        {
            "key": key,
            "title": title,
            "count": len(groups[key]),
            "files": [p.name for p in groups[key]],
            # What each stage had to say, joined -- so "12 documents, 66
            # assumptions" sits under the heading rather than being lost.
            "note": "; ".join(by_stage[s].headline for s in stages if s in by_stage),
        }
        for key, title, stages in _GROUPS
        if key in groups
    ]


def _bundle_name(key: str, config: ResolvedConfig) -> str:
    """What the archive is saved as.

    Built from :func:`~pharma_layout.naming.artifact_name`'s stem with the group
    spliced in, exactly as :func:`~pharma_layout.sop.files.booklet_name` splices
    a Section letter -- so the archive carries the same project tokens and
    revision as every file inside it, and sorts beside them in a folder rather
    than away from them.
    """
    title = next((t for k, t, _s in _GROUPS if k == key), "Everything")
    stem = name_token(title)
    tail = artifact_name(config, "bundle", ".zip")
    return f"{stem}_{tail.removeprefix('PACKAGE_')}"


def _headline(result: ChainResult) -> str:
    """One line for the top of the results panel, off the stage reports."""
    ran = [r for r in result.reports if not r.skipped]
    return (
        f"{len(result.artifacts)} file(s) from {len(ran)} stage(s), "
        f"on option {result.option}."
    )


#: The model the API route asks. The Claude Code route names none and lets that
#: tool resolve its own alias, which is why only one of the two appears here.
_API_MODEL: Final = "claude-sonnet-5"


def _configured(
    out: Path, settings: Mapping[str, Any], *, instruction_revision: str = ""
) -> ResolvedConfig:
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
    # Through the same door as every other setting, so it lands in the config
    # digest and therefore in Appendix A. A run that recorded its instruction
    # anywhere else would be recording it somewhere nothing checks.
    if instruction_revision:
        values = {**values, "meta.instruction_revision": instruction_revision}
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

    The twelve planning names come off Step 6's own module table rather than
    being retyped here. Retyping them would be a second list of what the twelve
    documents are, and the two would disagree the first time one was renamed --
    leaving a chip labelled after a document nobody wrote.
    """
    from pharma_layout.plan.orchestrator import MODULES  # noqa: PLC0415 - avoids a cycle

    known = {
        artifact_name(config, "file1", ".xlsx"): "Room register",
        artifact_name(config, "equipment", ".xlsx"): "Equipment register",
        artifact_name(config, "file3", ".docx"): "Schematic diagrams",
        artifact_name(config, "file4", ".docx"): "Area programme",
        artifact_name(config, "file2", ".svg"): "Floor plan (vector source)",
        # §7 names the raster as Output File 3 and the vector as "its
        # deterministic vector source", so the raster is the one called the
        # floor plan and the SVG is labelled for what it is.
        artifact_name(config, "file2", ".png"): "Floor plan",
        artifact_name(config, "model", ".json"): "Model",
        artifact_name(config, "validation", ".json"): "Validation",
        artifact_name(config, "options", ".docx"): "Equipment options report",
        artifact_name(config, "volume0", ".docx"): "SOP Volume 0 -- master manual",
        EM1_NAME: "Equipment Matrix 1",
        EM2_NAME: "Equipment Matrix 2",
        VENDOR_LIST_NAME: "Vendor list",
        CACHE_NAME: "Vendor lookup cache",
    }
    from pharma_layout.plan.orchestrator import MODULE_STEMS  # noqa: PLC0415

    for (title, _build), stem in zip(MODULES, MODULE_STEMS, strict=True):
        known[artifact_name(config, stem, ".docx")] = title
        known[artifact_name(config, stem, ".xlsx")] = title
    return known.get(name, _section_label(name, config))


def _section_label(name: str, config: ResolvedConfig) -> str:
    """A per-drug SOP booklet, named after its drug rather than its file.

    There is one Section per product and the product set is the input's, so
    there is no fixed table to look these up in. The label inverts exactly what
    :func:`~pharma_layout.sop.files.booklet_name` composed -- ``SECTION_``, the
    letter, the drug, then the same project tail every artifact carries -- so
    the two stay in step through a project rename rather than only until one.
    """
    tail = artifact_name(config, "booklet", ".docx").removeprefix("SECTION_")
    if not name.startswith("SECTION_") or not name.endswith(f"_{tail}"):
        return name
    middle = name[len("SECTION_") : -(len(tail) + 1)]
    letter, _, drug = middle.partition("_")
    if not drug:
        return name
    return f"SOP Section {letter} -- {drug.replace('_', ' ').title()}"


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
#: The package this build runs from, whose `spec_ref` citations the coverage
#: report reads. Not the repository: an installed copy has no repository.
_PACKAGE_ROOT: Final = Path(__file__).resolve().parent

PAGE: Final = (resources.files("pharma_layout.web") / "index.html").read_text(encoding="utf-8")
