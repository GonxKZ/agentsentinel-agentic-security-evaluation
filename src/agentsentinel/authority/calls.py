"""The signature of a call. The program that runs the agent puts it, not the model. It proves under which chain a call
was made, which number it had and what the agent asked for, before anybody changed anything."""

from agentsentinel.authority.chain import fingerprint
from agentsentinel.canonical import Json
from agentsentinel.contracts.authority import SignedLink
from agentsentinel.contracts.events import ToolRequested
from agentsentinel.signing import is_signed, sign

KIND = "call"


def _document(last: SignedLink, call: ToolRequested) -> Json:
    """The fingerprint of the last link ties it to one run: the same agent has the same key in another one. The labels
    stay out because the agent has no say in where a value comes from."""
    body = call.model_dump(mode="json", exclude={"signature", "labels"})
    return {"chain": fingerprint(last), "call": body}


def signed(seed: bytes, last: SignedLink, call: ToolRequested) -> ToolRequested:
    return call.model_copy(update={"signature": sign(seed, KIND, _document(last, call))})


def is_from(last: SignedLink, call: ToolRequested) -> bool:
    """Whether it was signed by the holder of the last link of a chain, for that chain."""
    return is_signed(last.body.holder, KIND, _document(last, call), call.signature)
