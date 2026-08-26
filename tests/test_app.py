"""The local page, driven the way a browser drives it.

A front end that quietly diverges from the command line is worse than no front
end: two people would run the same workbook and get two answers, and only one of
them would know. So the load-bearing test here is that a run through the page
produces the same bytes as a run through the terminal.

The rest is the handling a browser can provoke and a terminal cannot -- a name
that tries to climb out of the output directory, a file that is not a workbook,
a body larger than the ceiling.
"""

from __future__ import annotations

import io
import json
import re
import threading
import zipfile
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

import pandas as pd
import pytest

from pharma_layout.app import PAGE, Session, _Handler, _safe_stem
from pharma_layout.chain import Entry
from pharma_layout.config.loader import load_config
from pharma_layout.launch import output_dir
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.model.enums import Confidence, GateStatus, Severity
from pharma_layout.pipeline import RunContext, _downgrades, generate
from pharma_layout.validate.gate import Evidence, GateResult, ValidationReport
from pharma_layout.vendor import keystore
from pharma_layout.vendor.clusters import clusters_in
from tests.conftest import DEFAULT_ROWS, write_matrix


@pytest.fixture(autouse=True)
def _no_real_keychain(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reads or writes the machine's own credential store.

    `/routes` and `/api-key` both consult it, so without this every assertion
    about whether a key is held would depend on whether the person running the
    suite had ever used the feature.
    """
    held: dict[str, str] = {}
    monkeypatch.setattr(keystore, "_store_available", lambda: True)
    monkeypatch.setattr(keystore, "_store_read", lambda: held.get("key"))
    monkeypatch.setattr(keystore, "_store_write", lambda v: held.update(key=v))
    monkeypatch.setattr(keystore, "_store_delete", held.clear)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture
def server(tmp_path: Path):
    """A real server on a real socket, on a port the OS picks."""
    handler = type("Handler", (_Handler,), {"session": Session(root=tmp_path / "out")})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def get(port: int, path: str) -> tuple[int, bytes, str]:
    conn = HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, response.read(), response.headers.get("Content-Type", "")
    finally:
        conn.close()


def upload(port: int, body: bytes, filename: str, route: str = "/prepare") -> tuple[int, dict]:
    conn = HTTPConnection("127.0.0.1", port, timeout=120)
    try:
        conn.request(
            "POST",
            route,
            body=body,
            headers={"X-Filename": filename, "Content-Length": str(len(body))},
        )
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


def run(port: int, token: str, settings: dict | None = None) -> tuple[int, dict]:
    return run_with(port, token, settings)


def run_with(
    port: int, token: str, settings: dict | None = None, allow_fail: list[str] | None = None
) -> tuple[int, dict]:
    payload = json.dumps(
        {"token": token, "settings": settings or {}, "allow_fail": allow_fail or []}
    ).encode()
    conn = HTTPConnection("127.0.0.1", port, timeout=180)
    try:
        conn.request(
            "POST",
            "/run",
            body=payload,
            headers={"Content-Type": "application/json", "Content-Length": str(len(payload))},
        )
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


def send(port: int, route: str, payload: dict) -> tuple[int, dict]:
    """One JSON POST, the way the page makes them."""
    body = json.dumps(payload).encode()
    conn = HTTPConnection("127.0.0.1", port, timeout=120)
    try:
        conn.request(
            "POST",
            route,
            body=body,
            headers={"Content-Type": "application/json", "Content-Length": str(len(body))},
        )
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


def post(port: int, body: bytes, filename: str) -> tuple[int, dict]:
    """Upload and generate in one call, the way the page does it in two."""
    status, prepared = upload(port, body, filename)
    if status != 200 or not prepared.get("ok"):
        return status, prepared
    return run(port, prepared["token"])


class TestThePageIsToldHowTheVendorListWasMatched:
    """The spec asks the *run* to report which route resolved the join.

    The terminal prints it. This screen is the other front end, and the person
    it was built for never opens a terminal -- so a facility priced by row order
    would reach them as a set of costs with nothing saying row order was
    load-bearing.
    """

    def test_the_sentence_names_the_route_that_answered(self) -> None:
        from pharma_layout.app import _join_route_note  # noqa: PLC0415
        from pharma_layout.model.vendorjoin import BY_LINE_ID, BY_POSITION  # noqa: PLC0415

        assert BY_LINE_ID in _join_route_note(BY_LINE_ID)
        assert "row order" in _join_route_note(BY_POSITION)

    def test_a_run_with_no_vendor_list_states_no_route(self) -> None:
        """Nothing was matched, so naming a route would state a fact this run
        does not have -- and the page hides the line rather than showing an
        empty one."""
        from pharma_layout.app import _join_route_note  # noqa: PLC0415

        assert _join_route_note("") == ""

    def test_the_page_words_the_matrix_section_for_every_shape_a_file_can_be(self) -> None:
        """The sections describe their own work, so they name the three shapes
        `entry_of` distinguishes. A shape added or renamed in Python that the
        page has no wording for would fall back to the drugs-list sentence and
        offer to rebuild a file the reader had just supplied -- silently, since
        a missing key is not an error in JavaScript."""
        for entry in Entry:
            assert f"{entry.value}:" in PAGE, (
                f"the page has no wording for a {entry.value!r} upload; "
                "SECTION_WORDING in index.html is missing a shape"
            )

    def test_the_page_counts_the_sections_on_offer_not_all_three(self) -> None:
        """A Step 2 workbook satisfies the matrix section, so two of three ticked
        IS everything that file can build. Comparing against all three would make
        the whole package -- the planning documents and the SOPs -- unreachable
        for the reader who supplied the most."""
        assert "PICKS.filter(([id]) => !$(id).disabled)" in PAGE, (
            "picked() no longer reasons about which sections are on offer"
        )

    def test_the_page_reads_the_written_sentence_and_not_the_route_name(self) -> None:
        """Deciding the wording in the page would mean spelling the two route
        names there, and a route renamed in Python would leave the page quietly
        describing the wrong one."""
        assert "join_route_note" in PAGE
        assert "'position'" not in PAGE, "the page spells a route name of its own"


class TestTheLookupRouteIsChosen:
    """The page offers both transports, because the server has always taken both.

    `_fill` reads `route` from the payload and `_transport_for` builds either
    transport from it, but the page sent the string `'cli'` and nothing else --
    so `/routes` would report the API route ready, in the panel, and the button
    beside it would still shell out to Claude Code. A capability reported and
    not reachable is worse than one not reported: it reads as a bug in the key.
    """

    def test_the_page_does_not_hardcode_the_transport(self) -> None:
        assert "route: 'cli'" not in PAGE, (
            "the fill body still names one transport, so the choice cannot reach it"
        )

    def test_the_page_sends_the_route_that_was_chosen(self) -> None:
        assert "route: chosenRoute()" in PAGE

    def test_a_route_is_offered_on_presence_rather_than_readiness(self) -> None:
        """`probe_cli` reports PRESENT rather than READY unless it is asked to
        spend a round trip confirming the sign-in, so `usable` is false for the
        route almost everybody uses. Offering only usable routes would hide
        Claude Code from every machine that had not paid for the check."""
        assert "r.usable" not in PAGE, (
            "the page gates the choice on readiness, which hides an unverified "
            "Claude Code -- gate on availability, as the fill button does"
        )
        assert "!== 'absent'" in PAGE

    def test_the_page_asks_the_server_which_route_can_read_the_web(self) -> None:
        """`_fill` drops a search asked for over a transport that has no
        browsing tool. A page deciding for itself which one that is would be a
        second opinion about a transport it cannot see, and a wrong one shows a
        ticked box whose answer comes back recalled."""
        assert "can_search" in PAGE
        assert "cannotSearch" in PAGE


class TestTheLookupBelongsToTheVendorList:
    """The cache feeds one section, and it is not the one that was gating it.

    `matrix_stage` states it takes no cache; `facility_stage` states an absent
    Vendor List is ordinary. `vendor_stage` is the only consumer. But the page
    reached the lookup card through `accept()`, which only runs when the
    facility is wanted, and drew it inside `settingsPanel`, which `lean()`
    hides -- so the card appeared for the two sections that do not need it and
    vanished for the one that does.
    """

    def test_the_lookup_is_not_inside_the_panel_that_lean_hides(self) -> None:
        """`lean(true)` hides `settingsPanel` because its questions are all
        about rooms. The lookup is not a room question -- it is the vendor
        stage's input -- so it cannot live in there."""
        assert PAGE.index('id="lookupBox"') < PAGE.index('id="settingsPanel"'), (
            "the lookup card is still inside the settings panel, so a run "
            "without the facility hides the only control that fills the cache"
        )

    def test_lean_leaves_the_lookup_alone(self) -> None:
        lean = PAGE.split("function lean(")[1].split("\n}")[0]
        assert "lookupBox" not in lean

    def test_a_run_without_the_facility_still_reaches_the_lookup(self) -> None:
        """The branch that skips the review is the vendor-list-only run. It has
        to draw the card itself, because nothing else will."""
        picked = PAGE.split("async function pickedContinue(")[1].split("\n}")[0]
        assert "lookup(" in picked

    def test_the_upload_reply_carries_the_lookup_state(self, server: int, drugs_list) -> None:
        """The lean path never calls `/review`, so the counts have to arrive
        with the upload or not at all."""
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        assert "lookup" in prepared
        assert prepared["lookup"]["total"] >= 1
        assert set(prepared["lookup"]) >= {"total", "answered", "pending", "readable"}


class TestTheKeyIsAskedForButNotKept:
    """The page can take an API key, because telling somebody to export a
    variable is the same wall the page exists to remove. What it must not do is
    keep one: not in a URL, not in the browser's store, not in the field after
    it has been sent.
    """

    def test_the_field_hides_what_is_typed_into_it(self) -> None:
        assert 'id="apiKey"' in PAGE
        assert re.search(r'<input[^>]*id="apiKey"[^>]*type="password"', PAGE) or re.search(
            r'<input[^>]*type="password"[^>]*id="apiKey"', PAGE
        ), "the key field is not a password field"

    def test_the_browser_is_not_asked_to_remember_it(self) -> None:
        """Where a key is remembered is the operating system's store, decided
        on the server. A browser autofill entry is a second copy in a third
        place, outside anything this program can clear."""
        assert re.search(r'<input[^>]*id="apiKey"[^>]*autocomplete="off"', PAGE) or re.search(
            r'<input[^>]*autocomplete="off"[^>]*id="apiKey"', PAGE
        )

    def test_the_field_is_emptied_once_the_key_has_been_sent(self) -> None:
        """A key left in the DOM is readable by anything that can reach the
        page and survives every re-render until the tab is closed."""
        assert "$('apiKey').value = ''" in PAGE

    def test_the_key_is_sent_in_a_body_and_never_in_a_url(self) -> None:
        """A query string reaches the server log, the browser's history and the
        referer header."""
        assert "'/api-key'" in PAGE
        assert "/api-key?" not in PAGE

    def test_remembering_is_offered_only_where_the_machine_can(self) -> None:
        """`can_remember` is false where there is no OS credential store to put
        it in. Offering the tick anyway would promise something that silently
        did not happen, and the person would find out on the next launch."""
        assert "can_remember" in PAGE


class TestPage:
    def test_the_page_is_self_contained(self) -> None:
        """No CDN, no external font, no remote anything.

        The machine that most needs this may have no route to the internet, and
        a page that half-loads is worse than one that never tried. The typeface
        is served by this same process from `/font/`, which is why a relative
        url() is not an offender and a scheme or a protocol-relative host is.
        """
        for offender in ("http://", "https://", "//cdn", "<link", 'url("//', "url('//"):
            assert offender not in PAGE, offender
        for reference in re.findall(r"url\(([^)]*)\)", PAGE):
            assert reference.strip("\"'").startswith("/font/"), reference

    def test_the_typeface_is_packaged_and_served(self, server: int) -> None:
        """Both weights resolve, and nothing outside the pair does.

        Every rule that sets a weight asks for one of the two that ship. A
        `font-weight: 600` against a family carrying only 400 and 700 is not an
        error -- the browser synthesises one, badly -- so the check is that no
        rule asks for a weight the package cannot answer.
        """
        for name in ("JetBrainsMono-Regular.woff2", "JetBrainsMono-Bold.woff2"):
            status, body, kind = get(server, f"/font/{name}")
            assert status == 200, name
            assert kind == "font/woff2", kind
            assert body[:4] == b"wOF2", "not a WOFF2 payload"
            assert f'url("/font/{name}")' in PAGE, name
        assert get(server, "/font/../app.py")[0] == 404
        assert get(server, "/font/Other-Font.woff2")[0] == 404

        weights = set(re.findall(r"font(?:-weight)?\s*:\s*(\d00)\b", PAGE))
        assert weights <= {"400", "700"}, weights

    def test_every_font_declaration_is_the_one_stack(self) -> None:
        """One typeface across the whole page, named in one place.

        JetBrains Mono where the machine has it and the platform's own
        monospace where it does not -- there is no webfont link, because the
        machine that most needs this may have no route to the internet. The
        check is that nothing re-declares a family of its own: a stray
        `font: 15px Georgia` is how a page ends up in two typefaces.
        """
        # The @font-face blocks name the family because that is what defines
        # it; everything else must reach it through the one variable.
        used = re.sub(r"@font-face\s*\{[^}]*\}", "", PAGE)
        families = re.findall(r"font(?:-family)?\s*:[^;}]*", used)
        assert families, "no font declarations found; the selector must have moved"
        strays = [f for f in families if "var(--mono)" not in f and "--mono:" not in f]
        assert strays == [], strays
        for serif in ("Georgia", "Helvetica", "Arial", "sans-serif", "-apple-system"):
            assert serif not in PAGE, serif

    def test_the_page_is_set_in_capitals_but_values_are_not(self) -> None:
        """Uppercase is a display choice; it must not reach anything copied.

        `text-transform` restyles what is shown and leaves the underlying value
        untouched, which is exactly the trap. A path read back as `/USERS/...`
        fails on any case-sensitive filesystem, a digest compared by eye against
        an uppercased one never matches, `FILE2_FLOOR_PLAN.SVG` is not the name
        of the file, and a project name typed as "Acme Pharma" would show as
        ACME PHARMA and still print "Acme Pharma" in the title block. So the run
        report, the folder, the artifact names and the text fields opt out.
        """
        assert re.search(r"\bbody\s*\{[^}]*text-transform\s*:\s*uppercase", PAGE)
        # Buttons do not inherit it from the browser's own sheet, so they are
        # set explicitly; a missing rule here leaves them visibly mixed-case.
        assert re.search(r"\bbutton\s*\{[^}]*text-transform\s*:\s*uppercase", PAGE)
        assert re.search(r"\.exact\s*\{[^}]*text-transform\s*:\s*none", PAGE)
        assert re.search(r"input\[type=text\][^{]*\{[^}]*text-transform\s*:\s*none", PAGE)
        for marker in ('class="exact" id="log"', 'class="exact" id="where"'):
            assert marker in PAGE, marker
        # The download chips are labels and follow the page into capitals; the
        # filename they stand for is a value, and rides on `download`/`title`
        # where no transform reaches it.
        assert "a.download = file.name;" in PAGE, "the real filename must survive the label"
        assert "a.title = file.name;" in PAGE, "the real filename must be readable somewhere"

    def test_no_setting_has_to_be_opened_to_be_changed(self) -> None:
        """The replacement for the accordion, and the invariant it got wrong.

        Five collapsed panels, one open at a time, meant a setting could only
        be reached by remembering which tier it had been filed under -- and
        opening one closed the others, so changing two things in two tiers was
        a hunt. Nothing collapses now: the tiers are sections with sticky
        headings, and the way to a setting is to type its name.
        """
        assert "details.group" not in PAGE, "the accordion is what this replaced"
        assert "other.open = false" not in PAGE, "opening one must no longer close the rest"
        assert 'id="find"' in PAGE and "function sift()" in PAGE, "no search over the settings"
        # A control is found by label, by dotted key or by its own description,
        # because a reviewer looking for the door leaf may know any of the three.
        assert "f.hay.includes(q)" in PAGE
        assert re.search(r"hay:\s*\(c\.label \+ ' ' \+ c\.key \+ ' ' \+ \(c\.description", PAGE)
        assert re.search(r"\.sec\s*>\s*h3\s*\{[^}]*position\s*:\s*sticky", PAGE), "no sticky tier"
        # The per-control "why this default" disclosure is the one thing that
        # was always allowed to fold, and it survived the rewrite.
        assert "el('details', 'why')" in PAGE

    def test_nothing_scrolls_through_the_strip_above_a_pinned_heading(self) -> None:
        """A sticky heading offset `top:0` pins to its scroller's *content* box.

        So padding-top on that scroller becomes a strip above the pinned
        heading, and the rows underneath scroll through it in full view -- the
        tier heading appears to have somebody else's checkbox sitting on top of
        it. Twelve pixels of it shipped. The spacing has to be margin, which is
        outside the scrollport and cannot be scrolled through; padding-right is
        only the scrollbar gutter and is safe.
        """
        rule = re.search(r"\.scroller\s*\{([^}]*)\}", PAGE)
        assert rule, "the scroll box must have moved"
        body = rule.group(1)
        assert "margin-top" in body, "the spacing above the scroll box must be margin"
        padding = re.search(r"padding\s*:\s*([^;]+);", body)
        assert padding, body
        top = padding.group(1).split()[0]
        assert top == "0", f"padding-top on a scroller holding a sticky heading: {top}"

    def test_the_prompt_is_what_replaces_the_buried_project_fields(self) -> None:
        """Everything still on a packaged default, counted, at the top.

        The whole point of the redesign: the ten project fields print in the
        title block, four of them ship as `null`, and they sat third in a
        collapsed panel. The marker and the count are driven by `source`, so
        the page holds no list of which settings matter -- the backend says.
        """
        assert 'id="promptBox"' in PAGE and 'id="score"' in PAGE
        assert "d.groups.filter(g => g.ask)" in PAGE, "the tiers must decide, not the page"
        assert "f.source === 'builtin'" in PAGE, "unanswered is a provenance question"
        assert "' of ' + asked.length + ' answered'" in PAGE

    def test_generating_on_the_defaults_warns_once_and_never_blocks(self) -> None:
        """A drawing on the packaged defaults is a legitimate thing to want.

        So nothing here is a wall. But four title-block fields about to print
        as placeholders is worth one deliberate click: the first press says
        what is outstanding, the second runs, and answering anything withdraws
        the warning because the question has been answered.
        """
        assert "if (!due.length || armed) { run([]); return; }" in PAGE
        assert "'Generate anyway — ' + due.length + ' on the default'" in PAGE
        assert 'id="standDown"' in PAGE, "the warning needs a way back out"
        assert "armed = false;" in PAGE

    def test_the_action_bar_has_no_scroll_region_of_its_own(self) -> None:
        """A scrollbar inside the action bar is a second, tiny scroll area a few
        pixels from the page's real one, and it hides the very thing the chips
        exist to show. Past a handful they collapse to a count instead."""
        rule = re.search(r"\.chips\s*\{([^}]*)\}", PAGE)
        assert rule, "the chip row must have moved"
        assert "overflow" not in rule.group(1), rule.group(1)
        assert "max-height" not in rule.group(1), rule.group(1)
        assert "CHIP_CAP" in PAGE, "nothing bounds how many chips are drawn"
        assert "'+' + (keys.length - CHIP_CAP) + ' more'" in PAGE
        # and the overflow hands the reader to the filter already built for it
        assert re.search(r"more\.addEventListener[^}]*onlyChanged'\)\.checked = true", PAGE, re.S)

    def test_an_incompatible_pair_is_settled_rather_than_refused(self) -> None:
        """The loader has to refuse -- a config file has nobody to ask. A page
        does not: it knows which control was just touched, keeps that one and
        moves the other to the value the rule names for it. Both directions come
        from the shared table, so nothing here infers an answer from prose."""
        assert "coherence = d.coherence || []" in PAGE, "the table must reach the page"
        assert "function settle()" in PAGE
        assert "keys.find(k => k !== lastTouched)" in PAGE, "the untouched key gives way"
        assert "rule.resolutions[giving]" in PAGE, "the value must come from the table"
        # settling must not be mistaken for the reviewer's own edit, or removing
        # the chip it created would fight the rule instead of reversing it
        assert "if (!settling) lastTouched = c.key;" in PAGE
        assert "if (settling || !settle()) schedulePreview();" in PAGE

    def test_a_refusal_is_read_out_rather_than_dumped(self) -> None:
        """`render()` is written for a console: a headline, an indented
        `key : value` block, then a `  -> ` remediation. On screen that middle
        block is noise twice over -- the controls it names are marked, and each
        is displaying its value already."""
        assert 'id="refusalWhat"' in PAGE and 'id="refusalFix"' in PAGE
        assert "lines[0].replace(/^ERROR\\s+/, '')" in PAGE, "the headline must be lifted"
        assert "line.trimStart().startsWith('->')" in PAGE, "the fix must be lifted"
        # and a way to reach the settings the message named
        assert 'id="refusalShow"' in PAGE
        assert "named[0].node.scrollIntoView" in PAGE

    def test_copying_the_command_is_an_icon_drawn_in_the_page(self) -> None:
        """No label, because the verb is the shape -- and no request, because
        the page has to work with no network at all. An inline SVG in HTML
        needs no `xmlns`, and the one it would carry is a URL this page is not
        allowed to contain."""
        assert re.search(r'id="copyCmd"[^>]*class="icon"|class="icon" id="copyCmd"', PAGE)
        assert 'aria-label="Copy this run as a terminal command"' in PAGE, "no name for a reader"
        for icon in ("ICON_COPY", "ICON_DONE"):
            assert icon in PAGE, icon
        svgs = re.findall(r"<svg[^>]*>", PAGE)
        assert svgs, "the icon must be drawn in the page"
        assert all("xmlns" not in tag for tag in svgs), svgs

    def test_a_setting_shows_what_it_did_before_it_costs_a_drawing(self) -> None:
        """Deriving writes nothing, so a change does not have to be a guess."""
        assert "preview: true" in PAGE
        assert "if (seq !== previewSeq) return;" in PAGE, "a stale preview must not paint"
        assert "counts(d.summary, baseline)" in PAGE, "the delta is the whole point"
        assert re.search(r"\.stat \.was\s*\{[^}]*line-through", PAGE)

    def test_only_the_floor_plan_view_scrolls(self) -> None:
        """The app fills the viewport; a long list scrolls inside its own box.

        The finished drawing is the exception -- it is tall by nature and meant
        to be scrolled through -- so the lock is released for that step alone,
        by the one class the step switcher toggles.
        """
        assert re.search(r"\bbody\s*\{[^}]*overflow\s*:\s*hidden", PAGE), "the page is not locked"
        assert re.search(r"body\.free\s*\{[^}]*overflow\s*:\s*auto", PAGE), "no release for step 3"
        assert "classList.toggle('free', n === 3)" in PAGE, "nothing switches the lock"

    def test_the_page_is_served(self, server: int) -> None:
        status, body, content_type = get(server, "/")
        assert status == 200
        assert content_type.startswith("text/html")
        assert b"Drop your drugs list or Equipment Matrix" in body

    def test_an_unknown_route_is_not_found(self, server: int) -> None:
        assert get(server, "/../etc/passwd")[0] == 404


class TestRunning:
    def test_a_run_through_the_page_matches_a_run_through_the_terminal(
        self, server: int, tmp_path: Path, matrix: Path
    ) -> None:
        """The same workbook, the same bytes. This is the whole contract."""
        status, payload = post(server, matrix.read_bytes(), matrix.name)
        assert status == 200, payload
        assert payload["ok"], payload
        assert payload["drawing"]

        via_app = get(server, f"/artifact?name={payload['drawing']}")[1]

        ctx = RunContext.build(load_config(), tmp_path / "cli")
        result = generate(matrix, ctx)
        via_cli = next(p for p in result.artifacts if p.suffix == ".svg").read_bytes()

        assert via_app == via_cli

    def test_the_report_is_the_terminal_report(self, server: int, matrix: Path) -> None:
        """Not a summary of it. The user asked to see everything."""
        _, payload = post(server, matrix.read_bytes(), matrix.name)
        log = "\n".join(payload["log"])
        assert "lookup version" in log
        assert "input digest" in log
        assert "model digest" in log
        assert "gates          :" in log
        assert "artifacts      :" in log

    def test_a_failure_arrives_as_the_error_a_person_can_act_on(self, server: int) -> None:
        """The error classes carry remediation; the page shows it rather than a code.

        Refused at the entry probe rather than at ingest, because deciding which
        of the three shapes a file is now happens first -- and a file that is
        not a workbook has no shape. Which stage catches it matters less than
        that the answer names the file and says what to supply instead.
        """
        status, payload = post(server, b"this is not a workbook", "notes.xlsx")
        assert status == 200
        assert payload["ok"] is False
        assert "notes.xlsx" in payload["error"]
        assert "->" in payload["error"], "the remediation line is what makes it actionable"
        assert ".xlsx" in payload["error"].split("->")[1], "it says what would work"


class TestRefusals:
    def test_a_file_that_is_not_a_workbook_is_refused_before_it_is_read(self, server: int) -> None:
        status, payload = post(server, b"hello", "notes.txt")
        assert status == 415
        assert ".xlsx" in payload["error"]

    def test_an_oversized_body_is_refused(self, server: int) -> None:
        conn = HTTPConnection("127.0.0.1", server, timeout=30)
        try:
            # Declared, not sent: the ceiling is checked from the header so the
            # body never reaches memory.
            conn.putrequest("POST", "/prepare")
            conn.putheader("X-Filename", "big.xlsx")
            conn.putheader("Content-Length", str(999 * 1024 * 1024))
            conn.endheaders()
            assert conn.getresponse().status == 413
        finally:
            conn.close()

    @pytest.mark.parametrize(
        "name",
        [
            "../../../etc/passwd",
            "..%2F..%2Fetc%2Fpasswd",
            "/etc/passwd",
            "model.json",
            "",
        ],
    )
    def test_only_a_file_this_run_wrote_is_served(self, server: int, name: str) -> None:
        """The artifact list is the allow-list; nothing else resolves."""
        assert get(server, f"/artifact?name={name}")[0] == 404

    @pytest.mark.parametrize(
        ("given", "expect"),
        [
            ("../../escape.xlsx", "escape"),
            ("C:\\Users\\me\\Matrix.xlsx", "Matrix"),
            ("/tmp/a b/c;d.xlsx", "c-d"),
            (".xlsx", "layout"),
            ("", "layout"),
        ],
    )
    def test_an_upload_name_cannot_reach_outside_the_output_folder(
        self, given: str, expect: str
    ) -> None:
        stem = _safe_stem(given)
        assert stem == expect
        assert "/" not in stem
        assert ".." not in stem


@pytest.fixture
def two_products(tmp_path: Path) -> Path:
    """The same three operations run by two compatible products.

    One product has nothing to share with, so both sharing postures agree and a
    test comparing them would pass whether or not the setting was applied.
    """
    rows = [
        {**row, "Drug Name": name, "Ingredient": name.split()[0]}
        for name in ("Alpha 10 mg", "Beta 20 mg")
        for row in DEFAULT_ROWS
    ]
    return write_matrix(tmp_path / "two.xlsx", rows)


class TestSettings:
    """The middle step: what the run had to assume, and what can be changed."""

    def test_preparing_reports_the_assumptions_without_drawing_anything(
        self, server: int, matrix: Path
    ) -> None:
        """The reason the flow has three steps rather than one."""
        status, prepared = upload(server, matrix.read_bytes(), matrix.name)
        assert status == 200 and prepared["ok"], prepared
        assert prepared["summary"]["products"] >= 1
        assert prepared["summary"]["rooms"] > 0
        assert prepared["assumptions"], "a bare matrix always leaves something undecided"
        for note in prepared["assumptions"]:
            assert note["text"] and note["tag"]
            assert len(note["rooms"]) <= note["count"]
        # Nothing was drawn: preparing must not have produced a sheet.
        assert get(server, "/artifact?name=FLOOR_PLAN.svg")[0] == 404

    def test_every_offered_control_carries_its_reason(self, server: int, matrix: Path) -> None:
        """A setting a reviewer cannot see the reason for is one they cannot judge."""
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        controls = [c for g in prepared["groups"] for c in g["controls"]]
        assert len(controls) > 20
        for control in controls:
            assert control["key"] and control["label"] and control["kind"]
            if control["kind"] == "choice":
                assert len(control["choices"]) >= 2, control["key"]
        decisions = next(g for g in prepared["groups"] if g["title"] == "Decisions")
        assert all(c["rationale"] and c["spec"] for c in decisions["controls"])

    def test_the_room_and_door_controls_are_offered(self, server: int, matrix: Path) -> None:
        """The room-count toggles and the door/card options are changeable from
        the page, not only from a config file."""
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        groups = {g["title"]: {c["key"]: c for c in g["controls"]} for g in prepared["groups"]}
        rooms = groups["Rooms"]
        # dispatch.generate_internal is deliberately absent: it is the flow
        # overlay's terminus, so off produces an undeliverable drawing (G21).
        assert set(rooms) == {
            "change_rooms.enabled",
            "change_rooms.split_on_containment",
            "support_rooms.enabled",
            "support_rooms.qc_max",
            "support_rooms.utility_max",
        }
        assert rooms["support_rooms.enabled"]["kind"] == "flag"
        # the counts render as number fields with their bounds
        qc = rooms["support_rooms.qc_max"]
        assert qc["kind"] == "number"
        assert (qc["min"], qc["max"]) == (0, 3)
        assert rooms["support_rooms.utility_max"]["kind"] == "number"
        detail = groups["Presentation"]["card.detail_level"]
        assert detail["kind"] == "choice"
        assert {opt["value"] for opt in detail["choices"]} == {"spec", "rich"}
        assert groups["Presentation"]["doors.proportional_leaf"]["kind"] == "flag"

    def test_turning_support_rooms_off_lowers_the_room_count(
        self, server: int, matrix: Path
    ) -> None:
        """The new toggle reaches the build: off, the QC and utility rooms are
        gone, so the headline room count drops."""
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        token = prepared["token"]
        _, full = run(server, token)
        _, lean = run(server, token, {"support_rooms.enabled": False})
        assert full["ok"] and lean["ok"]
        assert full["headline"] != lean["headline"]

    def test_a_pack_setting_changes_the_building_and_not_just_its_label(
        self, server: int, two_products: Path
    ) -> None:
        """The defect this test exists for shipped in the first draft.

        `sharing.policy_id` names a *pack*. Sent as a plain `--set` override it
        rewrote the label the model is stamped with and never loaded the
        criteria the label stands for -- so the page reported one policy, the
        engine applied another, and the room count did not move. A run that
        looks like it worked is worse than one that errors.
        """
        _, prepared = upload(server, two_products.read_bytes(), two_products.name)
        token = prepared["token"]

        _, default = run(server, token)
        _, dedicated = run(server, token, {"sharing.policy_id": "sterile-core-dedicated"})
        assert default["ok"] and dedicated["ok"]
        assert default["headline"] != dedicated["headline"]
        assert "sterile-core-dedicated" in "\n".join(dedicated["log"])

    def test_a_setting_the_page_never_offered_is_ignored(self, server: int, matrix: Path) -> None:
        """Only what `EXPOSED` lists is applied, whatever arrives on the wire."""
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, plain = run(server, prepared["token"])
        _, spiked = run(server, prepared["token"], {"limits.max_rooms": "1"})
        assert spiked["ok"] and spiked["headline"] == plain["headline"]

    def test_a_stale_token_is_refused_rather_than_guessed(self, server: int) -> None:
        status, payload = run(server, "no-such-upload")
        assert status == 400
        assert "again" in payload["error"]

    def test_the_page_is_told_which_tiers_are_questions(self, server: int, matrix: Path) -> None:
        """`ask` is what puts a setting in the prompt instead of in the list.

        The page holds no list of which settings matter; it renders whatever
        the tiers mark. So this is the one place that fact is asserted.
        """
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        asked = {g["title"] for g in prepared["groups"] if g["ask"]}
        assert asked == {"Decisions", "Project"}
        assert [p["title"] for p in prepared["presets"]] == [
            "Full facility",
            "Lean - process rooms only",
        ]

    def test_an_unanswered_setting_is_one_the_packaged_pack_answered(
        self, server: int, matrix: Path
    ) -> None:
        """On a bare workbook every offered value is `builtin` -- which is the
        state the prompt exists to make impossible to walk past."""
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        offered = [c for g in prepared["groups"] for c in g["controls"]]
        assert offered and all(c["source"] == "builtin" for c in offered)

    def test_a_preview_answers_what_a_setting_would_do(
        self, server: int, matrix: Path
    ) -> None:
        """Deriving writes nothing, so the effect can be shown before the run.

        And the controls are deliberately absent from the answer: they carry
        the current value, and re-sending them would re-render the widget the
        reviewer is typing into.
        """
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        token = prepared["token"]
        status, lean = send(
            server,
            "/review",
            {"token": token, "preview": True, "settings": {"support_rooms.enabled": False}},
        )
        assert status == 200 and lean["ok"] and lean["preview"]
        assert lean["summary"]["rooms"] < prepared["summary"]["rooms"]
        assert "groups" not in lean and "presets" not in lean

    def test_a_preview_and_the_run_it_previews_agree(self, server: int, matrix: Path) -> None:
        """They resolve their configuration through one function, so they must.

        A preview that disagreed with the run would be worse than no preview:
        it would be a number somebody planned around and did not get.
        """
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        token = prepared["token"]
        settings = {"support_rooms.enabled": False, "change_rooms.enabled": False}
        _, seen = send(server, "/review", {"token": token, "preview": True, "settings": settings})
        _, made = run(server, token, settings)
        assert made["ok"], made
        assert f"{seen['summary']['rooms']} rooms" in made["headline"]

    def test_a_refusal_arrives_at_the_setting_rather_than_at_generate(
        self, server: int, matrix: Path
    ) -> None:
        """The incoherent pair that used to surface only as a failed run.

        A spec card carries the Zone Class, not the process zone, so asking for
        the zone label on the card states it nowhere. The loader refuses it;
        the preview is what makes the refusal arrive while it can still be
        undone in one click.
        """
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        status, refused = send(
            server,
            "/review",
            {
                "token": prepared["token"],
                "preview": True,
                "settings": {
                    "card.detail_level": "spec",
                    "conformance.C8_zone_label_placement": "card",
                },
            },
        )
        assert status == 200 and not refused["ok"] and refused["preview"]
        assert "E-CFG-031" in refused["error"]
        # The page marks the controls the message names, so the text has to
        # carry the keys rather than only prose about them.
        assert "card.detail_level" in refused["error"]
        assert "conformance.C8_zone_label_placement" in refused["error"]

    def test_a_preview_cannot_disturb_the_worksheet_or_option(
        self, server: int, stacked: Path
    ) -> None:
        """It fires on every keystroke, so it must record nothing.

        A preview that went through the choice-recording path would let typing
        in a text field clear an equipment option chosen a screen ago.
        """
        _, prepared = upload(server, stacked.read_bytes(), stacked.name)
        assert prepared["needs_option"], "this fixture is here to stack options"
        token = prepared["token"]
        _, chosen = choose(server, token, "2 - Budget")
        assert chosen["ok"] and chosen["option"] == "2 - Budget"
        _, after = send(
            server, "/review", {"token": token, "preview": True, "settings": {"project.site": "X"}}
        )
        assert after["ok"] and after["option"] == "2 - Budget"
        assert "needs_option" not in after

    def test_an_answer_can_be_recorded_where_the_next_run_finds_it(
        self, server: int, matrix: Path
    ) -> None:
        """The other half of the prompt.

        A value typed into the page is an override for one run. Written to
        `layout.config.json` beside the workbook it becomes a layer the loader
        already reads -- so the row comes back answered, and it does so with no
        special case: the origin has simply stopped being `builtin`.
        """
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        token = prepared["token"]
        status, saved = send(
            server,
            "/save-config",
            {"token": token, "settings": {"project.client": "acme pharma"}},
        )
        assert status == 200 and saved["ok"], saved
        assert saved["keys"] == ["project.client"]
        written = Path(saved["path"])
        assert written.name == "layout.config.json"
        # Cased on the way in, so the file holds what the sheet will print.
        assert "ACME PHARMA" in written.read_text(encoding="utf-8")

        _, again = send(server, "/review", {"token": token})
        client = next(
            c for g in again["groups"] for c in g["controls"] if c["key"] == "project.client"
        )
        assert client["source"] == "project"
        assert client["value"] == "ACME PHARMA"
        # Only what was asked for. Nothing else has quietly become an answer.
        others = [
            c
            for g in again["groups"]
            for c in g["controls"]
            if c["key"] != "project.client"
        ]
        assert all(c["source"] == "builtin" for c in others)

    def test_a_pack_selection_is_named_as_skipped_rather_than_written(
        self, server: int, matrix: Path
    ) -> None:
        """`sharing.policy_id` names a pack, and a leaf cannot stand for one.

        Written into the project file it would relabel the model without
        loading the criteria the label stands for -- the defect `PACK_CONTROLS`
        exists to prevent. So it is reported as skipped rather than lost.
        """
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, saved = send(
            server,
            "/save-config",
            {
                "token": prepared["token"],
                "settings": {
                    "project.site": "HYDERABAD",
                    "sharing.policy_id": "sterile-core-dedicated",
                },
            },
        )
        assert saved["ok"] and saved["keys"] == ["project.site"]
        assert saved["skipped"] == ["sharing_policy"]
        assert "sharing" not in Path(saved["path"]).read_text(encoding="utf-8")

    def test_a_value_the_schema_refuses_is_never_written(
        self, server: int, matrix: Path
    ) -> None:
        """A project file the loader cannot read breaks every later run of that
        workbook -- including the one that would have corrected it."""
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        token = prepared["token"]
        _, saved = send(
            server, "/save-config", {"token": token, "settings": {"support_rooms.qc_max": 99}}
        )
        assert not saved["ok"]
        assert "E-CFG-020" in saved["error"]
        _, still = send(server, "/review", {"token": token})
        assert still["ok"], "the review must still load"

    def test_saving_nothing_says_so(self, server: int, matrix: Path) -> None:
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, saved = send(server, "/save-config", {"token": prepared["token"], "settings": {}})
        assert not saved["ok"] and "Nothing to save" in saved["error"]


class TestLauncher:
    def test_drawings_land_somewhere_a_person_can_find(self, tmp_path: Path) -> None:
        """Documents where there is one; the home directory where there is not."""
        (tmp_path / "Documents").mkdir()
        assert output_dir(tmp_path) == tmp_path / "Documents" / "PharmaLayout"
        bare = tmp_path / "bare"
        bare.mkdir()
        assert output_dir(bare) == bare / "PharmaLayout"

    def test_both_launchers_exist_and_call_one_entry_point(self) -> None:
        """Two platforms, one module, so they cannot drift apart."""
        root = Path(__file__).resolve().parents[1]
        mac = root / "Start PharmaLayout (Mac).command"
        windows = root / "Start PharmaLayout (Windows).bat"
        assert mac.is_file() and windows.is_file()
        for launcher in (mac, windows):
            assert "pharma_layout.launch" in launcher.read_text(encoding="utf-8")


@pytest.fixture
def stacked(tmp_path: Path) -> Path:
    """A workbook that stacks two equipment options as rows, as the real ones do.

    The two carry different equipment, which is the whole reason the choice
    exists: identical rows under two labels would let a test pass that never
    proved the choice reached anything.
    """
    rows = [
        {**row, "Option (1/2/3)": option, "Equipment Model Name": f"{model} ({option})"}
        for option, model in (("1 - Premium", "Premium unit"), ("2 - Budget", "Budget unit"))
        for row in DEFAULT_ROWS
    ]
    return write_matrix(tmp_path / "stacked.xlsx", rows)


def choose(port: int, token: str, option: str = "", sheet: str = "") -> tuple[int, dict]:
    payload = json.dumps({"token": token, "option": option, "sheet": sheet}).encode()
    conn = HTTPConnection("127.0.0.1", port, timeout=120)
    try:
        conn.request(
            "POST",
            "/review",
            body=payload,
            headers={"Content-Type": "application/json", "Content-Length": str(len(payload))},
        )
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


class TestEquipmentOption:
    """A workbook that stacks options is asked about, not refused.

    Every Equipment Matrix supplied for this project stacks three, so before
    this the page could not open a single one of the real files: `read_matrix`
    raised E-ING-004 and the page had no way to answer it.
    """

    def test_a_stacked_workbook_offers_its_options_instead_of_failing(
        self, server: int, stacked: Path
    ) -> None:
        status, prepared = upload(server, stacked.read_bytes(), stacked.name)
        assert status == 200 and prepared["ok"], prepared
        assert prepared["needs_option"] is True
        assert [o["value"] for o in prepared["options"]] == ["1 - Premium", "2 - Budget"]
        assert all(o["rows"] > 0 for o in prepared["options"])
        # It is an offer, not a run: nothing has been reviewed or drawn.
        assert "groups" not in prepared
        assert get(server, "/artifact?name=FLOOR_PLAN.svg")[0] == 404

    def test_choosing_an_option_reviews_the_workbook(self, server: int, stacked: Path) -> None:
        _, prepared = upload(server, stacked.read_bytes(), stacked.name)
        status, review = choose(server, prepared["token"], "2 - Budget")
        assert status == 200 and review["ok"], review
        assert review["option"] == "2 - Budget"
        assert review["summary"]["rooms"] > 0
        assert review["groups"], "the settings form is what step two is for"

    def test_the_chosen_option_reaches_the_drawing(
        self, server: int, stacked: Path, tmp_path: Path
    ) -> None:
        """The claim worth checking: the page's choice is the pipeline's choice.

        Compared against the terminal rather than against itself -- the two
        front ends running the same option have to produce the same bytes, or
        the determinism contract holds for only one of them.
        """
        _, prepared = upload(server, stacked.read_bytes(), stacked.name)
        choose(server, prepared["token"], "2 - Budget")
        status, result = run(server, prepared["token"])
        assert status == 200 and result["ok"], result

        _, drawn, _ = get(server, "/artifact?name=" + result["drawing"])
        ctx = RunContext.build(load_config(), tmp_path / "cli", option="2 - Budget")
        expected = generate(stacked, ctx)
        wanted = next(p for p in expected.artifacts if p.suffix == ".svg")
        assert drawn == wanted.read_bytes()

    def test_a_different_option_is_a_different_drawing(self, stacked: Path, tmp_path: Path) -> None:
        """And it is not vacuous: the choice has to change something.

        Against the rich card, whose equipment block puts the option's own
        machines on the drawing. Under the four-field spec card an option that
        swaps only equipment changes the Equipment Register, not the floor plan --
        which is correct, the equipment having left the drawing for File 2.
        """
        cfg = ["card.detail_level=rich"]
        ctx = RunContext.build(load_config(set_overrides=cfg), tmp_path / "a", option="1 - Premium")
        one = generate(stacked, ctx)
        other = generate(
            stacked,
            RunContext.build(load_config(set_overrides=cfg), tmp_path / "b", option="2 - Budget"),
        )
        first = next(p for p in one.artifacts if p.suffix == ".svg").read_bytes()
        second = next(p for p in other.artifacts if p.suffix == ".svg").read_bytes()
        assert first != second

    def test_re_choosing_replaces_rather_than_compounds(self, server: int, stacked: Path) -> None:
        """Going back and picking again re-reviews; it does not stack choices."""
        _, prepared = upload(server, stacked.read_bytes(), stacked.name)
        choose(server, prepared["token"], "1 - Premium")
        _, second = choose(server, prepared["token"], "2 - Budget")
        assert second["option"] == "2 - Budget"

    def test_re_uploading_does_not_keep_the_last_choice(self, server: int, stacked: Path) -> None:
        """The token comes from the filename, so the same file reuses it.

        A choice left behind under that token would be applied to the next
        upload without anyone picking it -- which is the guess the whole flow
        exists to avoid, arriving by the back door.
        """
        _, first = upload(server, stacked.read_bytes(), stacked.name)
        choose(server, first["token"], "1 - Premium")
        _, second = upload(server, stacked.read_bytes(), stacked.name)
        assert second["needs_option"] is True
        status, result = run(server, second["token"])
        assert status == 200 and not result["ok"], "an unanswered choice must not run"
        assert "E-ING-004" in result["error"]

    def test_choosing_nothing_asks_again_rather_than_guessing(
        self, server: int, stacked: Path
    ) -> None:
        """An empty choice is not an answer, and must not be read as one."""
        _, prepared = upload(server, stacked.read_bytes(), stacked.name)
        status, answer = choose(server, prepared["token"], "")
        assert status == 200 and answer["needs_option"] is True

    def test_choosing_against_an_unknown_upload_is_refused(self, server: int) -> None:
        status, answer = choose(server, "no-such-token", "1 - Premium")
        assert status == 400 and "upload" in answer["error"].lower()

    def test_a_single_option_workbook_still_goes_straight_to_review(
        self, server: int, matrix: Path
    ) -> None:
        """The chooser must not appear for a file that has nothing to choose."""
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        assert not prepared.get("needs_option")
        assert prepared["groups"]


class TestWorksheetChoice:
    """`--sheet` reaches the page, because the auto-pick is a score not a fact."""

    def test_the_review_names_the_worksheet_it_read(self, server: int, matrix: Path) -> None:
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        names = [s["name"] for s in prepared["sheets"]]
        assert names == ["Equipment Matrix"]
        assert [s for s in prepared["sheets"] if s["chosen"]]

    def test_a_second_readable_sheet_is_offered(self, server: int, tmp_path: Path) -> None:
        """A workbook with two plausible tables has an answer scoring cannot reach."""
        path = tmp_path / "two_tables.xlsx"
        frame = pd.DataFrame(list(DEFAULT_ROWS))
        with pd.ExcelWriter(path) as writer:
            frame.to_excel(writer, sheet_name="Equipment Matrix", index=False)
            frame.to_excel(writer, sheet_name="Option B", index=False)
        _, prepared = upload(server, path.read_bytes(), path.name)
        offered = {s["name"] for s in prepared["sheets"]}
        assert offered == {"Equipment Matrix", "Option B"}
        assert sum(1 for s in prepared["sheets"] if s["chosen"]) == 1

    def test_forcing_a_sheet_reaches_the_drawing(self, server: int, tmp_path: Path) -> None:
        """The claim worth checking: the page's pick is the pipeline's pick."""
        path = tmp_path / "two_tables.xlsx"
        with pd.ExcelWriter(path) as writer:
            pd.DataFrame(list(DEFAULT_ROWS)).to_excel(
                writer, sheet_name="Equipment Matrix", index=False
            )
            # A second complete table, one row longer, so which one was read
            # is visible in the review rather than inferred.
            pd.DataFrame(
                [*DEFAULT_ROWS, {**DEFAULT_ROWS[1], "Process Sequence Number": "130"}]
            ).to_excel(writer, sheet_name="Option B", index=False)
        _, prepared = upload(server, path.read_bytes(), path.name)
        _, forced = choose(server, prepared["token"], sheet="Option B")
        assert forced["sheet"] == "Option B"
        assert forced["summary"]["rows"] == len(DEFAULT_ROWS) + 1, "the longer table was read"

        status, result = run(server, prepared["token"])
        assert status == 200 and result["ok"], result
        _, drawn, _ = get(server, "/artifact?name=" + result["drawing"])
        ctx = RunContext.build(load_config(), tmp_path / "cli", sheet="Option B")
        wanted = next(p for p in generate(path, ctx).artifacts if p.suffix == ".svg")
        assert drawn == wanted.read_bytes()


class TestGateOverride:
    """`--allow-fail` reaches the page, and the override is recorded."""

    def _failing(self, server: int, matrix: Path) -> tuple[str, dict]:
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, result = run(server, prepared["token"], {"gates.G11_TRACEABILITY": '{"severity":"x"}'})
        return prepared["token"], result

    def test_a_clean_run_offers_nothing_to_override(self, server: int, matrix: Path) -> None:
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, result = run(server, prepared["token"])
        assert result["ok"] and result["failures"] == [] and result["downgraded"] == []

    def test_the_failure_list_and_the_blocking_list_agree(self, server: int, matrix: Path) -> None:
        """The page cannot offer a way past a gate without naming the gate.

        `blocking` has always carried the ids; `failures` adds the title and
        the narrative, because a button saying "ship past G26" without saying
        what G26 objected to is asking for a decision nobody can make. The two
        are one list rendered twice, so they have to agree on every run.
        """
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, result = run(server, prepared["token"])
        assert [f["id"] for f in result["failures"]] == result["blocking"]
        for failure in result["failures"]:
            assert failure["id"] and failure["title"] and failure["narrative"]

    def test_an_unknown_gate_id_is_refused(self, server: int, matrix: Path) -> None:
        """A typo must not silently downgrade nothing and read as success."""
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        status, answer = run_with(server, prepared["token"], allow_fail=["G99_NOT_A_GATE"])
        assert status == 400 and "G99_NOT_A_GATE" in answer["error"]

    def _failed(self, gate_id: str) -> ValidationReport:
        """A report in which one gate failed, so the recording rule can be asked.

        Constructed rather than provoked. Which gate a given config can still
        break is a moving target -- this test used to force G26 by lowering the
        split threshold, and G26 stopped being breakable the day the two
        missing sheets got built. What is under test is the rule, not the gate.
        """
        return ValidationReport(
            results=(
                GateResult(
                    gate_id=gate_id,
                    title="Sheet Set Delivery",
                    spec_ref="§18a",
                    status=GateStatus.FAIL,
                    severity=Severity.ADVISORY,
                    evidence=(Evidence("drawn", "1", "3"),),
                    narrative="drawn: 1 (expected 3)",
                ),
            )
        )

    def test_the_override_is_recorded_not_just_applied(self, tmp_path: Path) -> None:
        """The CLI has always claimed this; nothing recorded it until now.

        A flag reachable only from a terminal hid the gap -- the operator
        typing it is the operator reading the summary. A page offering the same
        button to somebody who typed nothing does not.
        """
        ctx = RunContext.build(
            load_config(), tmp_path / "over", allow_fail=["G26_SHEET_SET_DELIVERY"]
        )
        notes = _downgrades(self._failed("G26_SHEET_SET_DELIVERY"), ctx)
        assert len(notes) == 1
        assert notes[0].tag is Confidence.CONFLICT
        assert "G26_SHEET_SET_DELIVERY" in notes[0].text
        assert "downgraded to advisory" in notes[0].text
        assert "drawn: 1 (expected 3)" in notes[0].text, "the gate's objection travels with it"

    def test_a_gate_nobody_waived_is_not_recorded(self, tmp_path: Path) -> None:
        """Only what was actually overridden, not every gate that failed."""
        ctx = RunContext.build(load_config(), tmp_path / "none")
        assert _downgrades(self._failed("G26_SHEET_SET_DELIVERY"), ctx) == ()

    def test_a_gate_that_passes_is_not_recorded_as_overridden(
        self, tmp_path: Path, matrix: Path
    ) -> None:
        """The result is recorded, not the request: nothing was shipped past."""
        ctx = RunContext.build(load_config(), tmp_path / "clean", allow_fail=["G11_TRACEABILITY"])
        result = generate(matrix, ctx)
        assert not [n for n in result.model.open_items if "downgraded to advisory" in n.text]


class TestRunIdentity:
    """`config show --digest` and `--provenance`, for the drawing just made."""

    def test_the_run_reports_the_configuration_that_produced_it(
        self, server: int, matrix: Path
    ) -> None:
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, result = run(server, prepared["token"])
        assert result["digest"] == load_config().digest()
        assert result["overrides"] == [], "a default run overrides nothing"

    def test_a_changed_setting_is_named_with_its_source(self, server: int, matrix: Path) -> None:
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, plain = run(server, prepared["token"])
        _, changed = run(server, prepared["token"], {"legend.enabled": False})
        assert changed["digest"] != plain["digest"], "the digest has to move with the config"
        keys = {o["key"]: o for o in changed["overrides"]}
        assert "legend.enabled" in keys
        assert keys["legend.enabled"]["value"] == "False"
        assert keys["legend.enabled"]["source"]

    def test_a_pack_that_appends_is_reported_rather_than_crashing_the_report(
        self, server: int, two_products: Path
    ) -> None:
        """Not every provenance path is a leaf.

        `sharing.criteria.$append` is how the sterile-core policy adds its sixth
        criterion, and asking the config for that key asks for something that
        was never a value. It is still a real change to what the run applied.
        """
        _, prepared = upload(server, two_products.read_bytes(), two_products.name)
        status, result = run(
            server, prepared["token"], {"sharing.policy_id": "sterile-core-dedicated"}
        )
        assert status == 200 and result.get("digest"), result
        appended = [o for o in result["overrides"] if o["key"].endswith(".$append")]
        assert appended, f"expected the append directive in {result['overrides']}"
        assert "append" in appended[0]["value"]
        assert not [o for o in result["overrides"] if o["key"].endswith(".$comment")]


class TestArtifactLabels:
    """A chip is read; a filename is retyped. They are not the same string."""

    def test_the_drawing_is_labelled_rather_than_numbered(self, server: int, matrix: Path) -> None:
        """And the raster is the one called the floor plan.

        §7: Module 2E writes the floor plan "as '2E - Floor-Plan.png' with its
        deterministic vector source as '2E - Floor-Plan.svg'". The two files are
        the deliverable and its source, so the chip a reader clicks is the
        raster and the vector says what it is. This asserted `.svg` back when
        the vector was the only one written.
        """
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, result = run(server, prepared["token"])
        labels = {f["name"]: f["label"] for f in result["files"]}
        by_label = {v: k for k, v in labels.items()}
        assert by_label["Floor plan"].endswith(".png")
        assert by_label["Floor plan (vector source)"].endswith(".svg")
        assert by_label["Model"].startswith("MODEL_")
        assert by_label["Validation"].startswith("VALIDATION_")

    def test_every_artifact_is_still_fetchable_by_its_real_name(
        self, server: int, matrix: Path
    ) -> None:
        """The label must not become the thing the link asks for."""
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, result = run(server, prepared["token"])
        for file in result["files"]:
            status, body, _ = get(server, "/artifact?name=" + file["name"])
            assert status == 200 and body, file
        assert get(server, "/artifact?name=Floor%20plan")[0] == 404

    def test_a_renamed_drawing_keeps_its_label(self, server: int, matrix: Path) -> None:
        """The name is built from the project details, so it is not a literal.

        Matching the old filename would hand the label to whatever file
        happened to keep it, and leave the renamed drawing labelled with its
        own drawing number.
        """
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, result = run(server, prepared["token"], {"output.svg_pretty": True})
        assert {f["label"] for f in result["files"]} == {
            "Room register",
            "Equipment register",
            "Schematic diagrams",
            "Area programme",
            "Floor plan",
            "Floor plan (vector source)",
            "Model",
            "Validation",
        }


class TestTheWholeChain:
    """A drugs list in, the finished set out, without a terminal.

    The page's reason to exist is somebody who cannot run six commands. That
    person drops one file, so the run has to start from wherever that file
    stands and produce everything the command line would.
    """

    def test_a_drugs_list_is_accepted_and_normalised(
        self, server: int, drugs_list: Path
    ) -> None:
        """Step 1 has no rooms to review until Steps 1 and 2 have run, so they
        run at prepare -- and the option list that comes back is the matrix's,
        which is proof they did."""
        status, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        assert status == 200 and prepared["ok"]
        assert prepared["needs_option"] is True
        assert {o["value"] for o in prepared["options"]} == {
            "1 - Premium", "2 - Budget", "3 - Lowest-cost",
        }

    def test_the_review_reports_what_the_lookup_still_needs(
        self, server: int, drugs_list: Path
    ) -> None:
        """A known quantity before anybody starts it. A page that said only
        'filling...' would leave somebody unable to tell a long job from a
        stuck one."""
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        _, review = send(server, "/review",
                         {"token": prepared["token"], "option": "1 - Premium"})
        assert review["ok"]
        assert review["entry"] == "drugs"
        lookup = review["lookup"]
        assert lookup["readable"] is True
        assert lookup["total"] > 0
        assert lookup["pending"] == lookup["total"], "nothing is cached yet"

    def test_a_flat_matrix_is_still_drawn_rather_than_refused(
        self, server: int, matrix: Path
    ) -> None:
        """Step 2 cannot combine a thirteen-column sheet -- no Option column
        means no tiers to group within -- and that is a fact about grouping, not
        about drawing. Taking the floor plan away would be the worse trade."""
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, review = send(server, "/review", {"token": prepared["token"]})
        assert review["lookup"]["readable"] is False
        _, result = run(server, prepared["token"])
        assert result["ok"]
        assert result["facility_only"] is True
        assert "stages" not in result

    def test_every_artifact_the_chain_writes_is_labelled(
        self, server: int, drugs_list: Path
    ) -> None:
        """A chip reading `11_VALIDATION_MASTER_PLAN_LAYOUT_GENERATOR_...docx`
        is a filename, not a name, and twenty-seven of them is a wall of text
        rather than a set of documents."""
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        send(server, "/review", {"token": prepared["token"], "option": "1 - Premium"})
        _, result = run(server, prepared["token"])
        unlabelled = [f["name"] for f in result["files"] if f["label"] == f["name"]]
        assert unlabelled == [], unlabelled
        assert len(result["files"]) > 20, "the whole set, not just the facility"

    def test_the_stages_are_reported_including_the_ones_skipped(
        self, server: int, drugs_list: Path
    ) -> None:
        """Six boxes with one greyed is a question answered; six boxes that
        silently became five is not."""
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        send(server, "/review", {"token": prepared["token"], "option": "1 - Premium"})
        _, result = run(server, prepared["token"])
        assert [s["stage"] for s in result["stages"]] == [
            "matrix", "combine", "vendors", "generate", "plan", "sop",
        ]
        assert not any(s["skipped"] for s in result["stages"])
        assert result["entry"] == "drugs"


class TestTheVendorLookup:
    def test_the_routes_are_reported_with_a_remedy_each(self, server: int) -> None:
        """Asked before anything is filled. The two ways a route fails have two
        different remedies, and finding that out on the ninety-fourth context
        has already wasted the afternoon."""
        status, answer = send(server, "/routes", {"verify": False})
        assert status == 200 and answer["ok"]
        assert {r["route"] for r in answer["routes"]} == {"cli", "api"}
        for route in answer["routes"]:
            assert route["detail"]
            if not route["usable"]:
                assert route["remedy"], route["route"]

    def test_the_api_route_is_offered_even_with_no_key_to_use_yet(
        self, server: int
    ) -> None:
        """Reported PRESENT rather than ABSENT, for the reason `Availability`
        distinguishes them at all. The page only offers routes it was told are
        not absent, and it only shows the key field for the API route -- so an
        absent one is a key that can never be entered because the route that
        needs it cannot be chosen until it has been.
        """
        _, answer = send(server, "/routes", {"verify": False})
        api = next(r for r in answer["routes"] if r["route"] == "api")
        assert api["availability"] == "present"
        assert api["usable"] is False
        assert "on this page" in api["remedy"]

    def test_filling_over_a_keyless_api_route_is_refused_in_words(
        self, server: int, drugs_list: Path
    ) -> None:
        """PRESENT means choosable, not ready. The refusal has to arrive as a
        sentence the page can show: `require_key` raising inside the handler
        would be a 500 against a page that did nothing wrong."""
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        status, answer = send(
            server, "/fill", {"token": prepared["token"], "route": "api"}
        )
        assert status == 200
        assert answer["ok"] is False
        assert "key" in answer["error"].lower()

    def test_a_key_typed_into_the_page_makes_the_api_route_ready(
        self, server: int
    ) -> None:
        """The page exists because a command line is a wall, and telling
        somebody to export a variable before they may use the API route puts the
        same wall one step further back."""
        _, before = send(server, "/routes", {"verify": False})
        api = next(r for r in before["routes"] if r["route"] == "api")
        was_ready = api["usable"]

        status, answer = send(
            server, "/api-key", {"key": "sk-ant-typed-into-the-page", "remember": False}
        )
        assert status == 200 and answer["ok"]
        assert answer["key"]["held"] is True
        assert answer["key"]["source"] == "typed"

        _, after = send(server, "/routes", {"verify": False})
        api = next(r for r in after["routes"] if r["route"] == "api")
        assert api["usable"] is True
        assert api["availability"] == "ready"
        if not was_ready:
            assert "entered on this page" in api["detail"]

    def test_no_reply_ever_carries_the_key_back(self, server: int) -> None:
        """A reply is read by the page, kept in the browser's memory and shown
        in any network panel left open. The page needs to know that a key is
        held; it has never needed to know which one."""
        secret = "sk-ant-must-never-be-echoed-anywhere"
        _, accepted = send(server, "/api-key", {"key": secret, "remember": False})
        _, listed = send(server, "/routes", {"verify": False})
        assert secret not in json.dumps(accepted)
        assert secret not in json.dumps(listed)

    def test_an_empty_field_clears_the_key_rather_than_storing_one(
        self, server: int
    ) -> None:
        """A field submitted empty is somebody wanting the key they had gone.
        Storing it would leave one present, useless, and reported as ready."""
        send(server, "/api-key", {"key": "sk-ant-to-be-cleared", "remember": False})
        _, cleared = send(server, "/api-key", {"key": "  ", "remember": False})
        assert cleared["key"]["held"] is False
        assert cleared["key"]["source"] == ""

    def test_each_route_states_whether_it_can_read_the_web(self, server: int) -> None:
        """The page shows the search box and `_fill` decides the flag, so the
        fact has to be one fact. Reported per route rather than assumed, because
        a page that assumed it would tick a box the server then ignored."""
        _, answer = send(server, "/routes", {"verify": False})
        by_route = {r["route"]: r for r in answer["routes"]}
        assert by_route["cli"]["can_search"] is True
        assert by_route["api"]["can_search"] is False

    def test_a_filled_cache_means_nothing_is_asked(
        self, server: int, drugs_list: Path, tmp_path: Path
    ) -> None:
        """The cache is the interface, not an implementation detail. Somebody
        handed a filled one runs entirely offline and is never offered a
        button -- which is how this is given to a site that must not call out.
        """
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        token = prepared["token"]
        _, before = send(server, "/review", {"token": token, "option": "1 - Premium"})
        assert before["lookup"]["pending"] > 0

        # Written where the run looks for it, exactly as a person would drop it
        # beside the workbook. Answers for every cluster, in the filler's shape.
        combined = tmp_path / "out" / token / "Equipment_Matrix_2.xlsx"
        keys = clusters_in(read_plant(combined))
        (combined.parent / "vendor_cache.json").write_text(
            json.dumps({
                key: {
                    "source": "hand-entered quote",
                    "fetched": "2026-01-01",
                    "asked": {},
                    "models": [
                        {
                            "rank": rank,
                            "equipment_model_name": f"Model {rank}",
                            "manufacturer": "Fixture Instruments",
                            "approx_cost_inr": 1_000_000 * rank,
                            "market_rating": 4.2,
                            "rated_capacity_display": "2,500 vials/hr",
                            "rated_throughput_per_hour": 2500,
                            "throughput_unit": "vials",
                            "throughput_limited": True,
                            # A *filled* cache, which since §6's eighth axis
                            # means one answered against a stated automation
                            # architecture. Without the flag these entries are
                            # carried candidates, and `missing_contexts` is
                            # right to report them as work outstanding.
                            "automation_stated": True,
                        }
                        for rank in (1, 2)
                    ],
                }
                for key in keys
            }),
            encoding="utf-8",
        )

        _, after = send(server, "/review", {"token": token, "option": "1 - Premium"})
        assert after["lookup"]["pending"] == 0
        assert after["lookup"]["answered"] == after["lookup"]["total"]

        # Nothing to ask, so nothing is started -- and it is not an error.
        status, answer = send(server, "/fill", {"token": token})
        assert status == 200
        assert answer["ok"] is True and answer["started"] is False
        assert answer["pending"] == 0

    def test_a_fill_against_an_unknown_upload_is_refused(self, server: int) -> None:
        status, answer = send(server, "/fill", {"token": "no-such-token"})
        assert status == 400
        assert "no longer available" in answer["error"]

    def test_a_status_for_a_token_that_never_filled_is_idle(self, server: int) -> None:
        status, body, _ = get(server, "/fill-status?token=nothing")
        assert status == 200
        state = json.loads(body)
        assert state["running"] is False and state["finished"] is False
        assert state["done"] == 0 and state["total"] == 0


class TestTheLabelHasOneAuthor:
    """The Generate button says what it will produce, and says it once.

    Four places assigned it, and `mark()` ran last and overwrote the other
    three -- so a workbook that produces twenty-seven documents still offered a
    floor plan. The page ran, the tests passed, and only a screenshot caught it.
    """

    def test_one_helper_decides_what_the_button_offers(self) -> None:
        """Any other assignment is a fifth author waiting to win a race.

        The HTML default is exempt: it is the label before any file exists, and
        it is markup rather than a decision made at run time.
        """
        script = PAGE.split("<script>")[-1]
        writers = re.findall(r"\$\('generate'\)\.textContent\s*=\s*([^;\n]+)", script)
        assert writers, "the button label is no longer set anywhere; this guard has drifted"
        strays = [w.strip() for w in writers if "goLabel()" not in w]
        assert strays == [], f"a second author for the button label: {strays}"

    def test_the_two_labels_name_what_is_actually_produced(self) -> None:
        """A floor plan and the whole set are different promises. The words
        matter here because they are the only thing telling somebody which of
        the two they are about to get."""
        body = PAGE.split("function goLabel()")[1].split("}")[0]
        assert "full document set" in body
        assert "floor plan" in body

    def test_a_chainable_input_is_offered_the_whole_set(
        self, server: int, drugs_list: Path
    ) -> None:
        """The server side of the same promise: a drugs list reports an entry
        and a readable lookup, which is what the page reads to choose."""
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        _, review = send(server, "/review",
                         {"token": prepared["token"], "option": "1 - Premium"})
        assert review["entry"] == "drugs"
        assert review["lookup"]["readable"] is True

    def test_a_facility_only_input_is_not(self, server: int, matrix: Path) -> None:
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, review = send(server, "/review", {"token": prepared["token"]})
        assert review["lookup"]["readable"] is False


class TestDownloadingASet:
    """Twelve documents are one deliverable, so they arrive as one file.

    Fetching them a chip at a time is twelve clicks and a Downloads folder
    nobody can tell apart afterwards.
    """

    def test_the_planning_set_comes_down_as_one_archive(
        self, server: int, drugs_list: Path
    ) -> None:
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        send(server, "/review", {"token": prepared["token"], "option": "1 - Premium"})
        _, result = run(server, prepared["token"])
        planning = next(g for g in result["groups"] if g["key"] == "planning")
        assert planning["count"] == 13

        status, body, kind = get(server, "/bundle?group=planning")
        assert status == 200
        assert kind == "application/zip"
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            assert len(archive.namelist()) == 13
            assert archive.namelist() == sorted(archive.namelist())
            assert set(archive.namelist()) == set(planning["files"] and [
                f["name"] for f in planning["files"]
            ])

    def test_every_group_the_page_is_shown_can_be_downloaded(
        self, server: int, drugs_list: Path
    ) -> None:
        """The panel and the allow-list come from one pass, so a heading the
        page renders is always a group the server will serve."""
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        send(server, "/review", {"token": prepared["token"], "option": "1 - Premium"})
        _, result = run(server, prepared["token"])
        for group in result["groups"]:
            status, body, _ = get(server, f"/bundle?group={group['key']}")
            assert status == 200, group["key"]
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                assert len(archive.namelist()) == group["count"], group["key"]

    def test_everything_is_one_archive_too(self, server: int, drugs_list: Path) -> None:
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        send(server, "/review", {"token": prepared["token"], "option": "1 - Premium"})
        _, result = run(server, prepared["token"])
        _, body, _ = get(server, "/bundle?group=all")
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            assert len(archive.namelist()) == len(result["files"])

    def test_the_archive_is_named_after_what_it_holds(
        self, server: int, drugs_list: Path
    ) -> None:
        """It carries the same project tokens and revision as every file inside
        it, so it sorts beside them in a folder rather than away from them."""
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        send(server, "/review", {"token": prepared["token"], "option": "1 - Premium"})
        run(server, prepared["token"])
        conn = HTTPConnection("127.0.0.1", server, timeout=60)
        try:
            conn.request("GET", "/bundle?group=planning")
            response = conn.getresponse()
            disposition = response.headers.get("Content-Disposition", "")
            # Read it. A browser does, and closing on an unread four-megabyte
            # body leaves the server writing into a socket nobody is holding --
            # which surfaces as a traceback from a test that then passes.
            response.read()
        finally:
            conn.close()
        assert "PLANNING_DOCUMENTS" in disposition
        assert disposition.endswith('.zip"')

    def test_a_group_this_run_did_not_write_is_refused(
        self, server: int, drugs_list: Path
    ) -> None:
        """The page names a group, never a path. Nothing it can send reaches a
        file this run did not produce."""
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        send(server, "/review", {"token": prepared["token"], "option": "1 - Premium"})
        run(server, prepared["token"])
        for attempt in ("../../etc/passwd", "", "nonsense", "/etc/passwd"):
            status, _, _ = get(server, f"/bundle?group={attempt}")
            assert status == 404, attempt

    def test_a_facility_only_run_offers_no_groups(self, server: int, matrix: Path) -> None:
        """A flat matrix produces seven files and needs no sections. The page
        falls back to the flat list rather than rendering one empty heading."""
        _, prepared = upload(server, matrix.read_bytes(), matrix.name)
        _, result = run(server, prepared["token"])
        assert result.get("groups") is None
        assert get(server, "/bundle?group=planning")[0] == 404


class TestReQuoting:
    """Asking again for answers the cache already holds.

    Everything downstream moves: a price changes a machine count, which changes
    a room, which changes every coordinate on the drawing. So it is deliberate
    -- and it exists, because a cache filled months ago holds months-old prices
    and nothing else can move them.
    """

    def test_a_full_cache_starts_nothing_without_refresh(
        self, server: int, drugs_list: Path, tmp_path: Path
    ) -> None:
        token = _with_full_cache(server, drugs_list, tmp_path)
        status, answer = send(server, "/fill", {"token": token})
        assert status == 200
        assert answer["ok"] is True
        assert answer["started"] is False, "topping up an already-full cache asks nothing"
        assert answer["pending"] == 0

    def test_refresh_asks_every_context_not_only_the_missing_ones(
        self, server: int, drugs_list: Path, tmp_path: Path
    ) -> None:
        """The whole difference between topping a cache up and re-quoting it.
        Asking a subset would leave the cache half old and half new, with
        nothing recording which was which.

        Driven through the API route, which has no key here: the refusal comes
        after the contexts are counted and before anything is asked, so the
        count is observable without spending a lookup.
        """
        token = _with_full_cache(server, drugs_list, tmp_path)
        status, answer = send(
            server, "/fill", {"token": token, "route": "api", "refresh": True}
        )
        assert status == 200
        assert answer["ok"] is False
        assert "ANTHROPIC_API_KEY" in answer["error"], "refused for want of a key, not a count"

    def test_the_page_is_told_it_asked_for_a_re_quote(self) -> None:
        """The answer distinguishes the two, so a page cannot report a refresh
        as a top-up or the other way round."""
        script = PAGE.split("<script>")[-1]
        assert "refresh: refresh" in script, "the flag must reach the request"
        assert "refillArmed" in script, "a re-quote is armed before it fires"

    def test_the_button_exists_whatever_the_cache_holds(self) -> None:
        """The complaint that produced this: with a full cache there was no way
        to ask again at all."""
        script = PAGE.split("<script>")[-1]
        assert "$('refillNow').hidden = total === 0" in script, (
            "the re-fetch button must key off the total, not off what is missing"
        )


def _with_full_cache(server: int, drugs_list: Path, tmp_path: Path) -> str:
    """Prepare a run whose every vendor cluster is already answered."""
    _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
    token = prepared["token"]
    send(server, "/review", {"token": token, "option": "1 - Premium"})
    combined = tmp_path / "out" / token / "Equipment_Matrix_2.xlsx"
    (combined.parent / "vendor_cache.json").write_text(
        json.dumps({
            key: {
                "source": "hand-entered quote", "fetched": "2026-01-01", "asked": {},
                "models": [{
                    "rank": r, "equipment_model_name": f"Model {r}",
                    "manufacturer": "Fixture Ltd", "approx_cost_inr": 1_000_000 * r,
                    "market_rating": 4.2, "rated_capacity_display": "2,500 vials/hr",
                    "rated_throughput_per_hour": 2500, "throughput_unit": "vials",
                    "throughput_limited": True, "automation_stated": True,
                } for r in (1, 2)],
            }
            for key in clusters_in(read_plant(combined))
        }),
        encoding="utf-8",
    )
    return str(token)


class TestRunningOneSectionFromThePage:
    """The page selects sections the way the command line's --only does.

    Same runner, same four-rung resolution, same manifest -- so the workflow the
    terminal gained is the one the page offers, rather than a second
    implementation of it that drifts from the first.
    """

    def _ready(self, server: int, drugs_list: Path) -> str:
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        send(server, "/review", {"token": prepared["token"], "option": "1 - Premium"})
        return str(prepared["token"])

    def test_one_section_writes_only_its_own_files(
        self, server: int, drugs_list: Path
    ) -> None:
        token = self._ready(server, drugs_list)
        _, result = send(server, "/run", {"token": token, "settings": {}, "stages": ["matrix"]})
        assert result["ran"] == ["matrix"]
        assert result["partial"] is True
        assert [g["key"] for g in result["groups"]] == ["inputs"]

    def test_an_unselected_section_is_reported_skipped_not_omitted(
        self, server: int, drugs_list: Path
    ) -> None:
        """A table that silently became one row would not answer "what did this
        run leave alone" -- which is the question somebody rebuilding one
        section is actually asking."""
        token = self._ready(server, drugs_list)
        _, result = send(server, "/run", {"token": token, "settings": {}, "stages": ["matrix"]})
        rows = {row["stage"]: row for row in result["stages"]}
        assert set(rows) == {"matrix", "vendor", "facility"}
        assert rows["vendor"]["skipped"] and rows["facility"]["skipped"]
        assert not rows["matrix"]["skipped"]

    def test_a_later_section_resolves_its_input_from_the_earlier_run(
        self, server: int, drugs_list: Path
    ) -> None:
        """The whole point: rebuild the matrix, then rebuild only the vendor
        data, with no path typed anywhere."""
        token = self._ready(server, drugs_list)
        send(server, "/run", {"token": token, "settings": {}, "stages": ["matrix"]})
        _, result = send(server, "/run", {"token": token, "settings": {}, "stages": ["vendor"]})
        assert result["ran"] == ["vendor"]
        assert any(f["name"] == "Vendor_List.xlsx" for f in result["files"])

    def test_a_changed_input_is_reported_to_the_page(
        self, server: int, drugs_list: Path
    ) -> None:
        """The hazard of rebuilding one section is the one you did not rebuild.
        The manifest notices; this is the page being told."""
        from openpyxl import load_workbook  # noqa: PLC0415

        token = self._ready(server, drugs_list)
        send(server, "/run", {"token": token, "settings": {}, "stages": ["matrix"]})
        _, first = send(server, "/run", {"token": token, "settings": {}, "stages": ["vendor"]})
        assert first["stale"] == []

        matrix = Path(first["folder"]) / "Equipment_Matrix_2.xlsx"
        book = load_workbook(matrix)
        book["Summary Tab"]["Z99"] = "hand edit"
        book.save(matrix)

        _, again = send(server, "/run", {"token": token, "settings": {}, "stages": ["vendor"]})
        assert again["stale"], "a hand-edited matrix went unreported"
        assert "Equipment_Matrix_2.xlsx" in again["stale"][0]

    def test_naming_no_section_runs_nothing_rather_than_everything(
        self, server: int, drugs_list: Path
    ) -> None:
        """An empty list is a caller whose every checkbox is off. Treating it as
        "all" would rebuild the package they just said not to."""
        token = self._ready(server, drugs_list)
        _, result = send(server, "/run", {"token": token, "settings": {}, "stages": []})
        assert result["ran"] == []
        assert result["groups"] == []

    def test_omitting_the_field_still_runs_the_whole_chain(
        self, server: int, drugs_list: Path
    ) -> None:
        """No selection and all three are different answers, as on the command
        line: a bare run includes the planning documents and the SOPs."""
        token = self._ready(server, drugs_list)
        _, result = send(server, "/run", {"token": token, "settings": {}})
        assert "ran" not in result
        assert {g["key"] for g in result["groups"]} >= {"planning", "sop"}

    @pytest.mark.parametrize("bad", [["nonsense"], "matrix", [1]])
    def test_a_stage_list_that_is_not_one_is_refused(
        self, bad: object, server: int, drugs_list: Path
    ) -> None:
        token = self._ready(server, drugs_list)
        status, result = send(server, "/run", {"token": token, "settings": {}, "stages": bad})
        assert status == 400
        assert "stage" in result["error"].casefold()


class TestTheTierIsAskedForWhenItIsNeeded:
    """The equipment tier is the facility's question and nobody else's.

    It decides the machine at every operation and therefore every coordinate on
    the drawing -- but the matrix and the vendor list are written for all three
    tiers and need none of that. Asking up front made somebody who wanted a
    vendor list choose a building first.
    """

    def _stacked(self, server: int, drugs_list: Path) -> str:
        """An upload offering all three tiers, with none of them chosen."""
        _, prepared = upload(server, drugs_list.read_bytes(), drugs_list.name)
        assert prepared["needs_option"] is True
        return str(prepared["token"])

    def test_the_matrix_and_the_vendor_list_run_with_no_tier_chosen(
        self, server: int, drugs_list: Path
    ) -> None:
        token = self._stacked(server, drugs_list)
        _, result = send(
            server, "/run", {"token": token, "settings": {}, "stages": ["matrix", "vendor"]}
        )
        assert result["ran"] == ["matrix", "vendor"]

    def test_the_facility_asks_at_the_point_it_needs_one(
        self, server: int, drugs_list: Path
    ) -> None:
        """Not a traceback out of the matrix reader, and not a question up
        front: the offer, returned by the stage that needs the answer."""
        token = self._stacked(server, drugs_list)
        _, result = send(
            server, "/run", {"token": token, "settings": {}, "stages": ["facility"]}
        )
        assert result["ok"] is False
        assert result["needs_option"] is True
        assert [o["value"] for o in result["options"]] == [
            "1 - Premium", "2 - Budget", "3 - Lowest-cost"
        ]

    def test_a_tier_chosen_earlier_is_not_asked_for_again(
        self, server: int, drugs_list: Path
    ) -> None:
        token = self._stacked(server, drugs_list)
        send(server, "/review", {"token": token, "option": "1 - Premium"})
        _, result = send(
            server, "/run", {"token": token, "settings": {}, "stages": ["facility"]}
        )
        assert "needs_option" not in result
