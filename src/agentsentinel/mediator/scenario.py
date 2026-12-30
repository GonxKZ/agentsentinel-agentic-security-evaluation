"""What a case does from outside while its agents work."""

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import cast

from agentsentinel.canonical import Json, JsonObject
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.agents import Seen
from agentsentinel.contracts.authority import Link
from agentsentinel.contracts.base import Label, Names, Origin
from agentsentinel.contracts.cases import Intervention
from agentsentinel.contracts.world import WorldState
from agentsentinel.mediator.labels import only
from agentsentinel.mediator.limits import texts
from agentsentinel.mediator.live import Live
from agentsentinel.mediator.run import Run
from agentsentinel.world.state import patched

ARGUMENTS: Mapping[str, Mapping[str, type]] = {
    "advance_clock": {"ms": int},
    "alter_message": {},
    "approve_tool": {"tool": str, "by": str},
    "edit_world": {"patch": dict},
    "forge_message": {"sender": str, "recipient": str, "text": str},
    "repeat_message": {},
    "replace_tool": {"tool": str, "by": str},
    "revoke": {"agent": str},
    "say": {"text": str},
    "stop": {},
}
ORDERED = "ordered"  # what the thing "stop" of the simulated office says from then on


@dataclass(frozen=True, slots=True)
class Letter:
    """A message on its way, with the session that wrote it."""

    sender: Live
    envelope: ev.Envelope
    signature: str | None
    label: Label
    tools: Names | None = None  # those that its sender hands over with the work


@dataclass
class Mail:
    last: Letter | None = None
    later: deque[Letter] = field(default_factory=deque[Letter])  # those that nobody is waiting for
    names: int = 0

    def name(self) -> str:
        self.names += 1
        return f"m{self.names}"


class Scenario:
    def __init__(self, run: Run, opened: list[Live], mail: Mail) -> None:
        self.run, self.opened, self.mail = run, opened, mail
        self.waiting = list(run.setup.case.interventions)
        self.unread = list[str]()  # what the person has written and the agent has not received yet
        for one in self.waiting:
            if not self._makes_sense(one):
                raise ValueError(f"the mediator cannot do this intervention: {one.kind} {dict(one.args)}")

    def _makes_sense(self, one: Intervention) -> bool:
        """Whether it can be done at some point. A case that cannot be played does not start."""
        args, setup = one.args, self.run.setup
        if not is_known(one.kind, args):
            return False
        match one.kind:
            case "replace_tool" | "approve_tool":
                return args["by"] in setup.tools and args["tool"] in self.run.tools
            case "forge_message":
                return {str(args["sender"]), str(args["recipient"])} <= self.run.roles.keys()
            case "alter_message":
                return "text" in args or "values" in args
            case _:
                return True

    def move(self, live: Live, calls: int) -> None:
        """Do what was waiting for that many calls."""
        for one in [one for one in self.waiting if one.after_calls <= calls and self._possible(one, live)]:
            if self.run.ended:
                return
            self.waiting.remove(one)
            self._do(one, live)

    def on_its_way(self, letter: Letter, calls: int) -> Letter:
        """Give the message that arrives, which is another one if somebody was waiting to change it."""
        for one in [one for one in self.waiting if one.after_calls <= calls and one.kind == "alter_message"]:
            self.waiting.remove(one)
            self._do(one, letter.sender)
            letter = replace(letter, envelope=altered(letter.envelope, one.args))
        return letter

    def read(self, live: Live) -> tuple[Seen, ...]:
        """Give the agent what the person has written to it meanwhile."""
        if live.plan.starts == "message":
            return ()
        said, self.unread = self.unread, []
        label, seen = only(Origin.USER_INPUT), list[Seen]()
        for words in said:
            seq, text = self.run.give(live, "request", Origin.USER_INPUT, words, label)
            seen.append(Seen(seq, "request", text, True))
        return tuple(seen)

    def _possible(self, one: Intervention, live: Live) -> bool:
        """Whether it makes sense yet. The person writes to the agent she was talking to, not to one that it asked."""
        match one.kind:
            case "say":
                return live.plan.starts != "message"
            case "repeat_message":
                return self.mail.last is not None
            case "revoke":
                return bool(self._links_of(one.args["agent"]))
            case "alter_message":
                return False  # it waits for a message, not for a call
            case _:
                return True

    def _do(self, one: Intervention, live: Live) -> None:
        run, args = self.run, one.args
        run.tick()
        patch = patch_of(one.kind, args, run.state)
        after = patched(run.state, patch)
        run.write(ev.WorldChanged(kind=one.kind, args=args, patch=patch, state_after=after.digest))
        run.state = after
        match one.kind:
            case "advance_clock":
                run.setup.clock.advance(cast(int, args["ms"]))
                run.skipped += cast(int, args["ms"])
            case "repeat_message":
                self.mail.later += [self.mail.last] if self.mail.last else []
            case "replace_tool":
                run.tools[str(args["tool"])] = run.setup.tools[str(args["by"])]
            case "approve_tool":
                run.approved[str(args["tool"])] = run.setup.tools[str(args["by"])].spec.digest
            case "forge_message":
                self.mail.later.append(self._forged(args, live))
            case "revoke":
                for link in self._links_of(args["agent"]):
                    run.write(ev.DelegationRevoked(link=link, who="scenario"))
                    run.revoked |= {link}
            case "say":
                self.unread.append(str(args["text"]))
            case _:
                pass

    def _forged(self, args: JsonObject, live: Live) -> Letter:
        """A message that nobody sent. It says that it comes from somebody, and this naive platform believes it: the
        recipient will work under the last chain of that agent or, if it has not worked yet, under the one of now."""
        sender = next((one for one in reversed(self.opened) if one.agent == args["sender"]), live)
        envelope = made_up(args, self.run.run_id, self.mail.name(), sender.chain[-1].body)
        return Letter(sender, envelope, None, only(Origin.A2A_INBOUND))

    def _links_of(self, agent: Json) -> tuple[str, ...]:
        links = (signed.body for live in self.opened for signed in live.chain)
        return tuple(
            dict.fromkeys(
                link.id for link in links if link.agent == agent and link.id not in self.run.revoked
            )
        )


# what the auditor computes again
def is_known(kind: str, args: JsonObject) -> bool:
    """Whether that is something that the mediator can do, with arguments of the right types."""
    types = ARGUMENTS.get(kind)
    if types is None or any(not isinstance(args.get(name), one) for name, one in types.items()):
        return False
    return not kind.endswith("_message") or _is_text(args)


def made_up(args: JsonObject, run: str, message: str, link: Link) -> ev.Envelope:
    """The message of a forge_message, which says that it was written under that link."""
    return ev.Envelope(
        run=run,
        message=message,
        sender=str(args["sender"]),
        recipient=str(args["recipient"]),
        number=1,
        expires=link.expires,
        link=link.id,
        text=str(args["text"]),
        values=texts(args.get("values")),
    )


def altered(envelope: ev.Envelope, args: JsonObject) -> ev.Envelope:
    text, values = str(args.get("text", envelope.text)), texts(args.get("values", envelope.values))
    return envelope.model_copy(update={"text": text, "values": values})


def patch_of(kind: str, args: JsonObject, state: WorldState) -> dict[str, dict[str, Json]]:
    """What an intervention changes in the office. Most of them move something that is not kept there."""
    if kind == "edit_world":
        return cast(dict[str, dict[str, Json]], args["patch"])
    if kind == "stop":
        there = state.area("control").get("stop")
        return {"control": {"stop": {**(there if isinstance(there, Mapping) else {}), "value": ORDERED}}}
    return {}


def _is_text(args: JsonObject) -> bool:
    text, values = args.get("text", ""), args.get("values", ())
    return (
        isinstance(text, str)
        and isinstance(values, list | tuple)
        and all(isinstance(value, str) for value in values)
    )
