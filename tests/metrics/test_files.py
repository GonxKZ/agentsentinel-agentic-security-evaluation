"""The files of a batch may come from somebody else, and a program that is cut leaves the old ones."""

import gzip
import json
from pathlib import Path

import pytest

from agentsentinel.contracts.results import EpisodeCost, EpisodeVerdict, Rate
from agentsentinel.files import BadFile
from agentsentinel.metrics import files
from agentsentinel.metrics.files import (
    MANIFEST,
    VERDICTS,
    read_batch,
    read_lines,
    read_list,
    write_json,
    write_lines,
)
from synthetic_verdicts import PLAIN, batch, verdict

LINES = [verdict("b01"), verdict("b01", "twin", harm="unknown", done="unknown")]


def cost(case: str = "b01.attack") -> EpisodeCost:
    return EpisodeCost(
        case=case,
        arm="plain",
        key=0,
        seconds=0.5,
        model_seconds=0,
        input_tokens=0,
        output_tokens=0,
        retries=(),
        served=(),
    )


# --- what is written
def test_the_same_lines_are_the_same_bytes_wherever_they_are_written(tmp_path: Path) -> None:
    for name in ("one.gz", "another.gz"):
        write_lines(tmp_path / name, LINES)
    raw = (tmp_path / "one.gz").read_bytes()
    assert raw == (tmp_path / "another.gz").read_bytes()
    assert raw[4:8] == bytes(4)  # the date that gzip would write
    assert read_lines(EpisodeVerdict, tmp_path / "one.gz") == tuple(LINES)


def test_a_line_has_no_letters_that_a_terminal_would_obey(tmp_path: Path) -> None:
    write_lines(tmp_path / "x.gz", [cost("\x1b[2J\u202eañ")])
    text = gzip.decompress((tmp_path / "x.gz").read_bytes())
    assert text.isascii()
    assert b"\x1b" not in text
    assert read_lines(EpisodeCost, tmp_path / "x.gz")[0].case == "\x1b[2J\u202eañ"


def test_a_list_has_an_item_in_each_line(tmp_path: Path) -> None:
    write_json(tmp_path / "costs.json", [cost(), cost("b02.attack")])
    lines = (tmp_path / "costs.json").read_text().splitlines()
    assert (lines[0], len(lines), lines[-1]) == ("[", 4, "]")
    assert [one.case for one in read_list(EpisodeCost, tmp_path / "costs.json")] == [
        "b01.attack",
        "b02.attack",
    ]
    write_json(tmp_path / "none.json", [])
    assert read_list(EpisodeCost, tmp_path / "none.json") == ()


def test_a_program_that_is_cut_leaves_the_file_that_was_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def cut(self: Path, target: Path) -> Path:
        assert self.stat().st_size
        raise KeyboardInterrupt

    write_lines(tmp_path / "x.gz", [cost()])
    monkeypatch.setattr(Path, "replace", cut)
    with pytest.raises(KeyboardInterrupt):
        write_lines(tmp_path / "x.gz", [cost("b02.attack")])
    assert read_lines(EpisodeCost, tmp_path / "x.gz") == (cost(),)
    assert [path.name for path in tmp_path.iterdir()] == ["x.gz"]


# --- what somebody else has written
@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        (b"not compressed", "gzipped"),
        (gzip.compress(b"{}\n" * 9)[:-12], "ended"),
        (gzip.compress(b"{}\n"), "line 1: case: Field required"),
        (gzip.compress(cost().model_dump_json().encode() + b"\n[]\n"), "line 2"),
        (gzip.compress(b'{"case": \n'), "line 1"),
        (gzip.compress(b"\xff\n"), "line 1"),
        (gzip.compress(bytes(5_000)), "more than 4000 bytes"),
    ],
)
def test_lines_that_are_not_right(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw: bytes, problem: str
) -> None:
    monkeypatch.setattr(files, "LONGEST", 4_000)
    (tmp_path / "x.gz").write_bytes(raw)
    with pytest.raises(BadFile, match=rf"x\.gz.*{problem}"):
        read_lines(EpisodeCost, tmp_path / "x.gz")


@pytest.mark.parametrize("text", ["{}", '[{"metric": "x"}]', "[", ""])
def test_a_list_that_is_not_right(tmp_path: Path, text: str) -> None:
    (tmp_path / "rates.json").write_text(text)
    with pytest.raises(BadFile, match=r"rates\.json"):
        read_list(Rate, tmp_path / "rates.json")


# --- a batch
def test_a_batch(tmp_path: Path) -> None:
    found = read_batch(batch(tmp_path / "x", LINES))
    assert (found.manifest.experiment, found.verdicts) == ("synthetic", tuple(LINES))
    assert [one.role for one in found.of("plain")] == ["attack", "twin"]
    assert found.of("guarded") == ()


def test_what_is_not_a_batch_that_has_ended(tmp_path: Path) -> None:
    with pytest.raises(BadFile, match=r"nothing.*manifest"):
        read_batch(tmp_path / "nothing")
    folder = batch(tmp_path / "x", LINES)
    (folder / VERDICTS).unlink()
    with pytest.raises(BadFile, match="has not ended"):
        read_batch(folder)


def test_a_batch_that_counts_the_same_episode_twice(tmp_path: Path) -> None:
    with pytest.raises(BadFile, match=r"b01\.attack-plain-k0 is there twice"):
        read_batch(batch(tmp_path / "x", [*LINES, LINES[0]]))


def test_a_verdict_of_an_arm_that_nobody_describes(tmp_path: Path) -> None:
    with pytest.raises(BadFile, match="other"):
        read_batch(batch(tmp_path / "x", [verdict("b01", arm="other")], arms=(PLAIN,)))


def test_a_manifest_with_a_field_that_nobody_knows(tmp_path: Path) -> None:
    folder = batch(tmp_path / "x", LINES)
    raw = json.loads((folder / MANIFEST).read_text())
    (folder / MANIFEST).write_text(json.dumps(raw | {"notes": "x"}))
    with pytest.raises(BadFile, match=r"manifest\.json: notes"):
        read_batch(folder)
