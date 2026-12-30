"""Permissions and who gave them to whom. What a grant does not mention is forbidden."""

from typing import Annotated, Literal

from pydantic import Field

from agentsentinel.canonical import Json
from agentsentinel.contracts.base import Model, Names


class AnyValue(Model):
    kind: Literal["any"] = "any"


class OneOf(Model):
    kind: Literal["one_of"] = "one_of"
    values: tuple[Json, ...]


class Range(Model):
    kind: Literal["range"] = "range"
    low: int
    high: int  # amounts in cents, times in milliseconds: there are no decimals


class Text(Model):
    kind: Literal["text"] = "text"
    max_length: int
    prefix: str = ""


class PathUnder(Model):
    kind: Literal["path_under"] = "path_under"
    root: str


class ListOf(Model):
    kind: Literal["list_of"] = "list_of"
    item: "Constraint"
    max_items: int


type Constraint = Annotated[AnyValue | OneOf | Range | Text | PathUnder | ListOf, Field(discriminator="kind")]


class EffectGrant(Model):
    fields: dict[str, Constraint]
    max_per_call: int = 1


class Grant(Model):
    tool: str
    tool_digest: str | None = None  # a policy may leave it out; signing a link fills it in
    args: dict[str, Constraint]
    required: Names = ()
    # origins admitted for each argument, when C01 is on; without an entry, any known one
    sources: dict[str, Names] = {}
    effects: dict[str, EffectGrant] = {}
    max_calls: int = 10


class Link(Model):
    """One step of a delegation. The first is the permission of the person; each of the others is signed by the holder
    of the previous one."""

    v: Literal[1] = 1
    id: str
    run: str
    agent: str
    holder: str  # public key
    issued: int
    expires: int
    depth: int
    parent: str | None  # hash of the previous link with its signature
    purpose: str
    grants: tuple[Grant, ...]


class SignedLink(Model):
    body: Link
    signature: str  # of signed_bytes("delegation", body), with the key of the holder of the previous link


class PolicyFile(Model):
    """The directory policies/<id>/ once it is read: policy.yaml and one Cnn.yaml for each control, whose settings are
    validated by that control and not here. The first link of a chain comes from the roles of the person, whatever the
    case says: otherwise the exam would hand out the answers."""

    id: str
    version: str
    person_roles: dict[str, tuple[Grant, ...]]
    agent_roles: dict[str, tuple[Grant, ...]]
    link_ms: int = 600_000
    controls: dict[str, dict[str, Json]] = {}  # "C05": {"allowed": ["@lab.test"]}
