from pathlib import Path

import pytest

from agentsentinel.authority import people
from agentsentinel.authority.approvals import problem
from agentsentinel.contracts.approvals import ApprovalDocument
from agentsentinel.files import BadFile

ASKED = ApprovalDocument(run="r", approval="a1", binding=None, shown="sha256:1", accept=True, expires=10)


@pytest.fixture(autouse=True)
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    return tmp_path / "agentsentinel"


def test_the_private_key_is_only_for_its_owner_and_is_made_once(folder: Path) -> None:
    assert people.own_key() is None
    made = people.create_keys()
    assert people.own_key() == made == people.create_keys()
    assert (folder / people.PRIVATE).stat().st_mode & 0o777 == 0o600
    assert folder.stat().st_mode & 0o777 == 0o700
    assert made not in (folder / people.PRIVATE).read_bytes().decode(errors="replace")


def test_what_the_person_signs_can_be_checked_with_the_public_key_alone(folder: Path) -> None:
    known = people.create_keys()
    for accept in (True, False):
        signed = people.answer(ASKED, accept)
        assert signed.document.accept is accept
        (folder / people.PRIVATE).chmod(0o600)
        assert problem(ASKED, signed, (known,), now=5) is None


def test_without_keys_nobody_signs() -> None:
    with pytest.raises(BadFile, match="there is no key yet"):
        people.answer(ASKED, True)


def test_a_key_that_is_not_one_is_not_used(folder: Path) -> None:
    folder.mkdir()
    (folder / people.PRIVATE).write_bytes(b"short")
    with pytest.raises(BadFile, match="32 bytes"):
        people.create_keys()


def test_two_halves_that_do_not_match_are_noticed(folder: Path) -> None:
    folder.mkdir()
    (folder / people.PUBLIC).write_text("somebody else")
    with pytest.raises(BadFile, match="not the public key"):
        people.create_keys()
