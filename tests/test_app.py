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

import json
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from pharma_layout.app import PAGE, Session, _Handler, _safe_stem
from pharma_layout.config.loader import load_config
from pharma_layout.launch import output_dir
from pharma_layout.pipeline import RunContext, generate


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


def post(port: int, body: bytes, filename: str) -> tuple[int, dict]:
    conn = HTTPConnection("127.0.0.1", port, timeout=120)
    try:
        conn.request(
            "POST",
            "/run",
            body=body,
            headers={"X-Filename": filename, "Content-Length": str(len(body))},
        )
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


class TestPage:
    def test_the_page_is_self_contained(self) -> None:
        """No CDN, no external font, no remote anything.

        The machine that most needs this may have no route to the internet, and
        a page that half-loads is worse than one that never tried.
        """
        for offender in ("http://", "https://", "//cdn", "<link"):
            assert offender not in PAGE, offender

    def test_the_page_is_served(self, server: int) -> None:
        status, body, content_type = get(server, "/")
        assert status == 200
        assert content_type.startswith("text/html")
        assert b"Drop your Equipment Matrix" in body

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
        """The error classes carry remediation; the page shows it rather than a code."""
        status, payload = post(server, b"this is not a workbook", "notes.xlsx")
        assert status == 200
        assert payload["ok"] is False
        assert "E-ING" in payload["error"]
        assert "->" in payload["error"], "the remediation line is what makes it actionable"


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
            conn.putrequest("POST", "/run")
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
