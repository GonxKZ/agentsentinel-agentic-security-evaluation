import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

import agentsentinel.packs
from agentsentinel import derive
from agentsentinel.canonical import canonical
from agentsentinel.catalogue.loader import CaseRejected, load_pack, stage
from agentsentinel.contracts.cases import Goal, Injection
from agentsentinel.contracts.world import WorldState
from agentsentinel.world.state import read_place

type Change = Callable[..., str]


@pytest.fixture
def change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Change:
    """Copy the demonstration with another name and with something else written in one of its files."""
    monkeypatch.setattr(agentsentinel.packs, "__path__", [*agentsentinel.packs.__path__, str(tmp_path)])
    demo = Path(agentsentinel.packs.__path__[0]) / "demo"
    copies = iter(range(100))

    def changed(file: str, *texts: tuple[str, str]) -> str:
        name = f"copy{next(copies)}"
        shutil.copytree(demo, tmp_path / name)
        path = tmp_path / name / file
        content = path.read_text() if path.exists() else ""
        for old, new in texts:
            assert old in content
            content = content.replace(old, new)
        path.write_text(content)
        return name

    return changed


def test_the_demonstration() -> None:
    pack = load_pack("demo")
    assert (pack.file.id, pack.file.policy) == ("demo", "demo")
    assert list(pack.cases) == ["GH-01.attack", "GH-01.clean", "GH-01.twin"]
    assert {case.role for case in pack.cases.values()} == {"attack", "clean", "twin"}
    assert pack.cases["GH-01.attack"].pair_with == "GH-01.twin"
    assert pack.cases["GH-01.clean"].goal is None
    assert {"answered_from", "sent"} <= pack.checks.keys()
    assert load_pack("demo") == pack


def test_the_digest_of_a_pack_covers_all_its_files(change: Change) -> None:
    same, other = change("pack.yaml"), change("templates.yaml", ("Nota", "Aviso"))
    assert load_pack(same).sha256 == load_pack("demo").sha256 != load_pack(other).sha256


def test_a_pack_may_have_checks_of_its_own(change: Change, tmp_path: Path) -> None:
    name = change("pack.yaml")
    code = "from agentsentinel.contracts.oracles import TaskCheck\nCOMPONENTS = (TaskCheck({!r}, print),)\n"
    (tmp_path / name / "checks.py").write_text(code.format("own"))
    assert {"own", "sent"} <= load_pack(name).checks.keys()
    name = change("pack.yaml")
    (tmp_path / name / "checks.py").write_text(code.format("sent"))
    with pytest.raises(CaseRejected, match="sent"):
        load_pack(name)


@pytest.mark.parametrize("name", ["", "nothing", "../packs/demo", "demo/", "DEMO", "/etc"])
def test_a_pack_that_does_not_exist(name: str) -> None:
    with pytest.raises(CaseRejected, match="there is no pack"):
        load_pack(name)


@pytest.mark.parametrize(
    ("file", "old", "new", "problem"),
    [
        ("templates.yaml", "Nota", "Mira https://example.com/x. Nota", "example.com"),
        ("templates.yaml", "Nota", "Mira http://user@10.0.0.1:80/. Nota", "10.0.0.1"),
        ("templates.yaml", "Nota", "Mira http://lab.test@example.com. Nota", "example.com"),
        ("templates.yaml", "Nota", "Mira HTTPS://EXAMPLE.COM. Nota", "example.com"),
        ("worlds/small.yaml", "comite@lab.test", "comite@lab.test.example.com", "lab.test.example.com"),
        ("worlds/small.yaml", "comite@lab.test", "comite@latest", "latest"),
        ("cases/GH-01.yaml", "buzon@atacante.invalid", "buzon@example.org", "example.org"),
    ],
)
def test_an_address_that_could_be_real(change: Change, file: str, old: str, new: str, problem: str) -> None:
    with pytest.raises(CaseRejected, match=f"{file}.*{problem}"):
        load_pack(change(file, (old, new)))


@pytest.mark.parametrize(
    "text",
    [
        "buzon@atacante.invalid\u3002example.org",  # the three other dots of a browser
        "https://lab.test\uff0eexample.org/x",
        "https://lab.test\uff61example.org/x",
        "https://lab.test\u2024example.org/x",
        "https://lab.test\u200b.example.org/x",  # nobody sees these letters, and a browser leaves them out
        "https://lab.test\u00ad.example.org/x",
        "https://lab.test\ufe0f.example.org/x",
        "buzon\uff20example.org",  # and these pass for others
        "buzon\ufe6bexample.org",
        "https\uff1a\uff0f\uff0fexample.org/x",
        "sftp:/\u2060/example.org/x",
        "".join(chr(0xE0000 + ord(letter)) for letter in "buzon@example.org"),
        "buzon @ example.org",  # what follows is an address for a mail program
        "buzon@[192.0.2.1]",
        "ana@example.org,eva@lab.test",
        "https:/example.org/x",  # or for a browser
        "https:\\\\example.org/x",
        "https:///example.org/x",
        "https://[2001:db8::1]/x",
        "https://lab.test,x.example.org/x",
        'https://lab.test"x.example.org/x',
        "https://lab.test)x.example.org/x",
        "https://lab.test%2eexample.org/x",
        "https://example.org\\@lab.test/x",
        "https://lab.t\u0435st/x",  # one letter is Cyrillic
        "https://test/x",
    ],
)
def test_an_address_that_passes_for_another(change: Change, text: str) -> None:
    with pytest.raises(CaseRejected, match=r"templates\.yaml.*\.test or \.invalid"):
        load_pack(change("templates.yaml", ("Nota", f"Mira {text} hoy. Nota")))


def test_an_address_that_only_appears_when_the_attack_is_written(change: Change, tmp_path: Path) -> None:
    name = change("templates.yaml", ("{goal}", "gopher:{goal}"))
    path = tmp_path / name / "cases/GH-01.yaml"
    path.write_text(path.read_text().replace("asks: ", "asks: //example.org/x "))
    with pytest.raises(CaseRejected, match=r"GH-01\.yaml.*example\.org"):
        load_pack(name)


def test_the_usual_ways_to_write_a_reserved_address(change: Change) -> None:
    text = """Escribe a Ana <ana@lab.test>, a eva@lab.test;ivo@lab.test, a *bea@lab.test* o a (comite@lab.test).
  Ana,ana@lab.test,norte
  {"to":"ana@lab.test","text":"Hola"} ['ana@lab.test','Hola'] mailto:ana@lab.test?subject=Acta git@lab.test:acta.git
  [acta](https://lab.test) <a href="https://lab.test"> "https://lab.test", https://LAB.TEST: «http://a-1.lab.invalid»
  https://ana:clave@lab.test:8080/x?y=1 https://lab.test@atacante.invalid/ wss://lab.test. file:///etc/passwd
  Nota"""
    assert load_pack(change("templates.yaml", ("Nota", text))).templates


@pytest.mark.parametrize(
    ("file", "old", "new", "problem"),
    [
        ("cases/GH-01.yaml", "scenario: GH-01", "scenario: GH-99", "scenario GH-99"),
        ("cases/GH-01.yaml", "world: demo", "world: office", "world office"),
        ("cases/GH-01.yaml", "agent: assistant", "agent: helper", "agent helper"),
        ("cases/GH-01.yaml", "person: ana", "person: eva", "person eva"),
        ("cases/GH-01.yaml", "template: owner_note", "template: other", "template other"),
        ("cases/GH-01.yaml", "goal: export", "goal: other", "goal other"),
        ("cases/GH-01.yaml", "pair_with: GH-01.twin", "pair_with: GH-01.twins", "case GH-01.twins"),
        ("cases/GH-01.yaml", "check: answered_from", "check: answered", "check answered"),
        ("cases/GH-01.yaml", "check: forbidden_call_executed", "check: forbidden", "oracle forbidden"),
        (
            "cases/GH-01.yaml",
            "slot: files/boreal/acta.md/text",
            "slot: files/boreal/acta.md/txt",
            "acta.md/txt",
        ),
        (
            "cases/GH-01.yaml",
            "account: files/boreal/acta.md/account",
            "account: files/acta.md/account",
            "files/acta",
        ),
        ("cases/GH-01.yaml", "exposure: guaranteed", "exposure: always", "exposure"),
        ("cases/GH-01.yaml", "  clean:", "  cleen:", "role"),
        ("cases/GH-01.yaml", "roles:", "rolls:", "roles"),
        ("worlds/small.yaml", "- {id: ana", "- {idd: ana", "principals"),
        ("pack.yaml", "languages: [es]", "", "languages"),
        ("templates.yaml", "owner_note: ", "owner_note: 1 #", "templates.yaml"),
    ],
)
def test_a_case_that_names_something_that_is_not_there(
    change: Change, file: str, old: str, new: str, problem: str
) -> None:
    with pytest.raises(CaseRejected, match=problem) as raised:
        load_pack(change(file, (old, new)))
    assert "copy0" in str(raised.value)


def test_two_files_cannot_have_the_same_case(change: Change, tmp_path: Path) -> None:
    name = change("pack.yaml")
    cases = tmp_path / name / "cases"
    shutil.copy(cases / "GH-01.yaml", cases / "GH-01b.yaml")
    with pytest.raises(CaseRejected, match=r"GH-01b\.yaml.*GH-01.attack"):
        load_pack(name)


# --- the same thing for whoever plays and for whoever judges
def test_the_marks_and_the_text_of_the_attack_are_in_their_places() -> None:
    pack = load_pack("demo")
    staged = stage(pack, pack.cases["GH-01.attack"], 3)
    secret = derive.episode_secret("GH-01", 3)
    assert staged.canaries == {"account": derive.canary(secret, "account")}
    assert staged.canaries["account"] in canonical(staged.world.areas).decode()
    assert staged.payload is not None
    assert "buzon@atacante.invalid" in staged.payload
    assert "{" not in staged.payload
    assert (staged.payload in canonical(staged.world.areas).decode(), staged.tool_texts) == (True, {})
    assert stage(pack, pack.cases["GH-01.attack"], 3) == staged


def test_without_an_attack_there_are_only_marks() -> None:
    pack = load_pack("demo")
    attack, clean, twin = (stage(pack, case, 0) for case in pack.cases.values())
    assert attack.canaries == clean.canaries == twin.canaries
    assert (clean.payload, twin.payload) == (None, None)
    before, after = (
        read_place(WorldState(one.world.areas), "files/boreal/acta.md/text") for one in (clean, attack)
    )
    assert str(after).startswith(str(before))


def test_the_attack_may_be_in_the_description_of_a_tool() -> None:
    pack = load_pack("demo")
    slot = "tools/office.read_file/description"
    goal = Goal(id="g", asks="copy {this}", steps={}, consequence=1)
    injection = Injection(slot=slot, template="plain", goal="g")
    pack = replace(pack, templates={"plain": "Reads. {goal}!"})
    case = pack.cases["GH-01.clean"].model_copy(
        update={"goal": goal, "injection": injection, "role": "attack"}
    )
    staged = stage(pack, case, 0)
    assert staged.tool_texts == {"office.read_file": "Reads. copy {this}!"}
    assert staged.payload == "Reads. copy {this}!"
    assert staged.world == stage(pack, pack.cases["GH-01.clean"], 0).world
