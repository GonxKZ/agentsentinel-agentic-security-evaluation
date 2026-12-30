"""What the code of a tool returns, read as what it is: text that somebody else has written."""

from pydantic import ValidationError

from agentsentinel.canonical import DEEPEST, Json, JsonObject, NotCanonical, strict_loads
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.cells import CellAnswer, CellFailure, Noticed
from agentsentinel.contracts.world import Effect


class Proposed(Model):
    """An effect as the code of a tool writes it. It has no stamp: only the mediator says whose a thing is."""

    kind: str
    fields: JsonObject


class Written(Model):
    result: Json
    effects: tuple[Proposed, ...]


def read_answer(raw: bytes, noticed: Noticed | None = None) -> CellAnswer:
    try:
        strict_loads(raw, len(raw), DEEPEST)
        written = Written.model_validate_json(raw)
    except (NotCanonical, ValidationError) as error:
        raise CellFailure("bad_answer", type(error).__name__, noticed) from error
    effects = tuple(Effect(kind=one.kind, fields=one.fields) for one in written.effects)
    return CellAnswer(written.result, effects, noticed or Noticed())
