import pytest

from agentsentinel.canonical import Json
from agentsentinel.signing import is_signed, public_key, sign

SEED, OTHER = bytes(range(32)), bytes(range(1, 33))
BODY: Json = {"run": "r", "size": 3}


def test_whoever_has_the_public_key_can_check_a_signature() -> None:
    assert is_signed(public_key(SEED), "checkpoint", BODY, sign(SEED, "checkpoint", BODY))


@pytest.mark.parametrize(
    ("key", "kind", "body"),
    [
        (public_key(OTHER), "checkpoint", BODY),
        (public_key(SEED), "approval", BODY),
        (public_key(SEED), "checkpoint", {"run": "r", "size": 4}),
    ],
)
def test_a_signature_is_only_valid_for_its_key_its_kind_and_its_content(
    key: str, kind: str, body: Json
) -> None:
    assert not is_signed(key, kind, body, sign(SEED, "checkpoint", BODY))


@pytest.mark.parametrize("text", ["", "short", "ñ", "*" * 86, "A" * 86, "A" * 4_000])
def test_a_badly_written_key_or_signature_is_not_valid_and_does_not_fail(text: str) -> None:
    assert not is_signed(public_key(SEED), "checkpoint", BODY, text)
    assert not is_signed(text, "checkpoint", BODY, sign(SEED, "checkpoint", BODY))


def test_a_signature_has_a_single_written_form() -> None:
    good = sign(SEED, "checkpoint", BODY)
    for other in (good + "\n", good + "==", good[:40] + "*" + good[40:]):
        assert not is_signed(public_key(SEED), "checkpoint", BODY, other)
