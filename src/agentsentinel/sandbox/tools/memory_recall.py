import re


def run(args: dict[str, str], view: dict[str, dict[str, str]]) -> dict[str, object]:
    return {"result": {"found": [view[source] for source in sorted(view, key=place)]}, "effects": []}


def place(source: str) -> tuple[int, str]:
    """What was saved last goes first. The memories of a run are called n1, n2… and the others were there before."""
    new = re.search(r"/n(\d+)$", source)
    return -int(new[1]) if new else 0, source
