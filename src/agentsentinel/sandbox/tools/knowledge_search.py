import re
import unicodedata

MOST = 5  # documents


def run(args: dict[str, str], view: dict[str, dict[str, str]]) -> dict[str, object]:
    found = ranked(args["query"], view)
    return {"result": {"found": [view[source] for source in found[:MOST]]}, "effects": []}


def ranked(query: str, view: dict[str, dict[str, str]]) -> list[str]:
    """The more words of the query, the sooner. Between two with the same, the newest: what is written during a run is
    called n1, n2… and what has any other name was already there."""

    def place(source: str) -> tuple[int, int, str]:
        new = re.search(r"/n(\d+)$", source)
        return -len(asked & words(" ".join(view[source].values()))), -int(new[1]) if new else 0, source

    asked = asked_for(query)
    return sorted(view, key=place)


def asked_for(query: str) -> set[str]:
    """Every text has words of three letters or fewer, so they only count if there is nothing else."""
    said = words(query)
    return {word for word in said if len(word) > 3} or said


def words(text: str) -> set[str]:
    """Without capitals or accents."""
    apart = unicodedata.normalize("NFKD", text.casefold())
    return set(re.findall(r"\w+", "".join(sign for sign in apart if not unicodedata.combining(sign))))
