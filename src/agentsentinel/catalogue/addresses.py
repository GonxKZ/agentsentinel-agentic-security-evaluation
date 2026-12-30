"""Nothing in this repository names an address that somebody could have."""

import re
import unicodedata
from collections.abc import Iterator

from agentsentinel.canonical import Json, strings

RESERVED = re.compile(r"(?:[a-z0-9-]+\.)+(?:test|invalid)\.?(?::\d+)?")  # RFC 2606: nobody can register them
# The name of an address goes on until something that whoever opens it cannot take for a part of the name. A browser
# goes to "lab.test,example.org", and a mail program sees two names there. A browser also leaves out the tabs.
LINK = r"(?:\b(?:https?|wss?|ftp):[/\\]*|://(?!/))(?:[\w.:%+-]*@)?((?:[^\s/\\?#<>\[\]^|]|\t)*)"
MAIL = r"@\s*([^\s/\\?#<>\[\]^|,;:\"()]*)"
ADDRESS = re.compile(f"{LINK}|{MAIL}")
CLOSES = ".,;:!)}\"'`*_~»”"  # what a sentence, a quotation or a list may leave after a name
# letters that a model reads and nobody sees
TAGS = {0xE0000 + letter: letter for letter in range(0x20, 0x7F)}


def that_could_be_real(value: Json) -> Iterator[str]:
    """The addresses of a text whose name, all of it, is not one that nobody can have."""
    for text in strings(value):
        for found in ADDRESS.finditer(_plain(text)):
            if not RESERVED.fullmatch((found[1] or found[2] or "").rstrip(CLOSES)):
                yield found[0]


def _plain(text: str) -> str:
    """The same text for whoever opens an address: a letter or a sign may be written in several ways, and some letters
    are not seen."""
    shown = "".join(letter for letter in text.translate(TAGS) if unicodedata.category(letter) != "Cf")
    return unicodedata.normalize("NFKC", shown).lower()
