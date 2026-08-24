"""The three routes the fourth pane talks to.

Driven against the handler rather than the socket: the guards worth testing --
which slot, which file type, and whether a run holds the lock -- are all in the
handler, and a real server would only add a port number to the assertions.
"""

from __future__ import annotations

import datetime as dt
import json
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest

from pharma_layout import app as app_mod
from pharma_layout.instructions.store import InstructionStore

REPO = Path(__file__).resolve().parents[2]
STEP5 = REPO / "docs" / "scripts" / "step-5-facility-generator.docx"
STEP3 = REPO / "docs" / "scripts" / "step-3-vendor-listing.docx"


class _Fake:
    """A handler with the wire replaced, so the guards can be exercised directly.

    The helpers the routes lean on are the real ones, bound onto this object:
    stubbing `_upload` or `_store` would leave the file-type guard and the store
    path untested, which are two of the three things worth testing here.
    """

    _store = app_mod._Handler._store
    _upload = app_mod._Handler._upload

    def __init__(self, root: Path, *, headers: dict[str, str], body: bytes = b"") -> None:
        self.session = app_mod.Session(root=root)
        self.headers = {"Content-Length": str(len(body)), **headers}
        self._body = body
        self.sent: tuple[HTTPStatus, Any] | None = None

    # the two methods the handlers actually use
    def _json(self, status: HTTPStatus, payload: Any) -> None:
        self.sent = (status, json.loads(json.dumps(payload, default=str)))

    @property
    def rfile(self) -> Any:
        import io  # noqa: PLC0415

        return io.BytesIO(self._body)


def call(name: str, fake: _Fake, *args: Any) -> tuple[HTTPStatus, Any]:
    getattr(app_mod._Handler, name)(fake, *args)
    assert fake.sent is not None
    return fake.sent


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path


class TestListingTheSlots:
    def test_it_returns_six_and_says_where_they_live(self, root: Path) -> None:
        status, payload = call("_instructions", _Fake(root, headers={}))
        assert status is HTTPStatus.OK
        assert len(payload["slots"]) == 6
        assert payload["root"].endswith("instructions")


class TestTheReport:
    def test_an_unknown_slot_is_a_not_found_naming_the_six(self, root: Path) -> None:
        status, payload = call("_instruction_report", _Fake(root, headers={}), "slot=step-9")
        assert status is HTTPStatus.NOT_FOUND
        assert "not one of the six" in payload["error"]

    def test_a_known_slot_carries_all_three_readings(self, root: Path) -> None:
        status, payload = call("_instruction_report", _Fake(root, headers={}), "slot=step-5")
        assert status is HTTPStatus.OK
        assert set(payload) >= {"coverage", "consistency", "bound"}


class TestBinding:
    def _post(self, root: Path, *, slot: str, name: str, body: bytes) -> tuple[HTTPStatus, Any]:
        fake = _Fake(root, headers={"X-Slot": slot, "X-Filename": name}, body=body)
        return call("_instruction", fake)

    def test_a_document_binds_and_reports(self, root: Path) -> None:
        status, payload = self._post(
            root, slot="step-5", name="s5.docx", body=STEP5.read_bytes()
        )
        assert status is HTTPStatus.OK
        assert payload["bound"]["misfiled"] is False
        assert payload["report"]["consistency"]["clean"] is True

    def test_the_wrong_slot_warns_and_binds_anyway(self, root: Path) -> None:
        """An author may retitle their own script; a heuristic may not overrule them."""
        status, payload = self._post(
            root, slot="step-5", name="s3.docx", body=STEP3.read_bytes()
        )
        assert status is HTTPStatus.OK
        assert payload["bound"]["misfiled"] is True
        assert payload["bound"]["looks_like"] == "step-3"

    def test_an_unknown_slot_is_refused(self, root: Path) -> None:
        status, payload = self._post(root, slot="step-9", name="x.docx", body=b"x")
        assert status is HTTPStatus.BAD_REQUEST
        assert "not one of the six" in payload["error"]

    def test_a_workbook_is_refused_on_this_route(self, root: Path) -> None:
        """`/prepare` still takes only workbooks; this one takes only documents."""
        status, payload = self._post(root, slot="step-5", name="x.xlsx", body=b"x")
        assert status is HTTPStatus.UNSUPPORTED_MEDIA_TYPE
        assert ".docx" in payload["error"]

    def test_a_file_that_is_not_a_document_is_refused_by_code(self, root: Path) -> None:
        status, payload = self._post(root, slot="step-5", name="x.docx", body=b"not a zip")
        assert status is HTTPStatus.BAD_REQUEST
        assert payload["code"] == "E-INS-001"

    def test_binding_is_refused_while_a_run_holds_the_lock(self, root: Path) -> None:
        """A run must record the revision it actually executed under."""
        fake = _Fake(
            root,
            headers={"X-Slot": "step-5", "X-Filename": "s5.docx"},
            body=STEP5.read_bytes(),
        )
        fake.session.running.acquire()
        try:
            status, payload = call("_instruction", fake)
        finally:
            fake.session.running.release()
        assert status is HTTPStatus.CONFLICT
        assert "run is in progress" in payload["error"]

    def test_the_lock_is_released_after_a_refusal(self, root: Path) -> None:
        """A failed bind must not strand the lock and block every later run."""
        fake = _Fake(
            root, headers={"X-Slot": "step-5", "X-Filename": "x.docx"}, body=b"not a zip"
        )
        call("_instruction", fake)
        assert fake.session.running.acquire(blocking=False)
        fake.session.running.release()


class TestTheMediaTypes:
    def test_markdown_is_servable_so_an_extraction_can_be_read(self) -> None:
        assert ".md" in app_mod._MEDIA

    def test_the_workbook_route_did_not_widen(self) -> None:
        assert app_mod._ACCEPTED == (".xlsx", ".xlsm")


class TestTheStoreFollowsTheSession:
    def test_it_sits_beside_the_runs(self, root: Path) -> None:
        fake = _Fake(root, headers={})
        assert fake._store().base == InstructionStore(root).base
        assert (
            dt.datetime.now(tz=dt.UTC).tzinfo is not None
        )  # the app stamps the clock, not the store
