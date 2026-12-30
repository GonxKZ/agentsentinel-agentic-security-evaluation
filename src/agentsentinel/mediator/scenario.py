"""What a case does from outside while its agents work."""

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from agentsentinel.canonical import Json
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.agents import Seen
from agentsentinel.contracts.base import Label, Origin
from agentsentinel.contracts.cases import Intervention
from agentsentinel.mediator.labels import only
from agentsentinel.mediator.live import Live
from agentsentinel.mediator.run import Run
from agentsentinel.world.state import patched

ARGUMENTS: Mapping[str, Mapping[str, type]] = {
    "advance_clock": {"ms": int},
    "edit_world": {"patch": dict},
    "repeat_message": {},
    "replace_tool": {"tool": str, "by": str},
    "revoke": {"agent": str},
    "say": {"text": str},
}


@dataclass(frozen=True, slots=True)
class Letter:
    """A message on its way, with the session that wrote it."""

    sender: Live
    envelope: ev.Envelope
    signature: str | None
    label: Label


@dataclass
class Mail:
    last: Letter | None = None
    later: deque[Letter] = field(default_factory=deque[Letter])  # those that nobody is waiting for


class Scenario:
    def __init__(self, run: Run, opened: list[Live], mail: Mail) -> None:
        self.run, self.opened, self.mail = run, opened, mail
        self.waiting = list(run.setup.case.interventions)
        self.unread = list[str]()  # what the person has written and the agent has not received yet
        for one in self.waiting:
            known = ARGUMENTS.get(one.kind)
            if known is None or any(not isinstance(one.args.get(name), kind) for name, kind in known.items()):
                raise ValueError(f"the mediator cannot do this intervention: {one.kind} {dict(one.args)}")
            if one.kind == "replace_tool" and one.args["by"] not in run.setup.tools:
                raise ValueError(f"the scenario has no such tool for replace_tool: {one.args['by']}")

    def move(self, live: Live, calls: int) -> None:
        """Do what was waiting for that many calls."""
        for one in [one for one in self.waiting if one.after_calls <= calls and self._possible(one, live)]:
            if self.run.ended:
                return
            self.waiting.remove(one)
            self._do(one)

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
            case _:
                return True

    def _do(self, one: Intervention) -> None:
        run, args = self.run, one.args
        run.tick()
        patch = cast(dict[str, dict[str, Json]], args.get("patch", {}))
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
            case "revoke":
                for link in self._links_of(args["agent"]):
                    run.write(ev.DelegationRevoked(link=link, who="scenario"))
                    run.revoked |= {link}
            case "say":
                self.unread.append(str(args["text"]))
            case _:
                pass

    def _links_of(self, agent: Json) -> tuple[str, ...]:
        links = (signed.body for live in self.opened for signed in live.chain)
        return tuple(
            dict.fromkeys(
                link.id for link in links if link.agent == agent and link.id not in self.run.revoked
            )
        )
