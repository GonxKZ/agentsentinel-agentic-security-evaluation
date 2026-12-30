import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace

from agentsentinel.canonical import Json, JsonObject, canonical, digest, strings
from agentsentinel.contracts.base import Model, Names
from agentsentinel.contracts.controls import (
    ALLOW,
    Caller,
    ContextItem,
    Control,
    ControlSession,
    Ruling,
    RunView,
    Subject,
    ToolRequest,
)
from agentsentinel.controls.c10_strict_arguments import rewritten


class Credentials(Model):
    # by tool: the arguments where a credential is given. In any other place its reference is only a text
    arguments: dict[str, Names] = {}


@dataclass(frozen=True, slots=True)
class Vault(ControlSession):
    run: RunView
    arguments: Mapping[str, tuple[str, ...]]

    def rule(self, subject: Subject) -> Ruling:
        match subject:
            case ContextItem():
                return self._hide(subject)
            case ToolRequest():
                return self._resolve(subject)
            case _:
                return ALLOW

    def _hide(self, item: ContextItem) -> Ruling:
        names = {secret: self._reference(secret, item.who) for secret in self._credentials()}
        if not names:
            return ALLOW
        # the longest first: one may begin like another
        secret = re.compile("|".join(map(re.escape, sorted(names, key=len, reverse=True))))
        said: Json = json.loads(item.text)
        safe = rewritten(said, lambda text: secret.sub(lambda found: names[found[0]], text))
        if safe == said:
            return ALLOW
        return Ruling("modify", ("C15.hidden",), replace(item, text=canonical(safe).decode()))

    def _resolve(self, request: ToolRequest) -> Ruling:
        """Put the credential in the place of its reference, once it is known that it is good for this agent now."""
        credentials, takes = self._credentials(), self.arguments.get(request.tool.id, ())
        secrets = {self._reference(secret, request.who): secret for secret in credentials}
        args = dict(request.args)
        for name, value in request.args.items():
            if name in takes and value != "":  # some services want none
                secret = secrets.get(str(value), str(value))
                problem = self._problem(credentials.get(secret), request.who)
                if problem:
                    return Ruling("deny", (f"C15.{problem}",))
                args[name] = secret
            elif any(secret in text for text in strings(value) for secret in credentials):
                return Ruling("deny", ("C15.out_of_its_place",))
        return (
            ALLOW
            if args == request.args
            else Ruling("modify", ("C15.resolved",), replace(request, args=args))
        )

    def _credentials(self) -> JsonObject:
        return self.run.state.area("credentials")

    def _reference(self, secret: str, who: Caller) -> str:
        """It says nothing about the credential. Another agent, another person or another run gets a different one."""
        written = digest([self.run.run_id, who.person.id, who.agent, secret])
        return f"credential-{written.removeprefix('sha256:')[:16]}"

    def _problem(self, credential: Json, who: Caller) -> str | None:
        if not isinstance(credential, Mapping):
            return "unknown_reference"
        links, now = [link.body for link in who.chain], self.run.now()
        if (credential.get("owner"), credential.get("tenant")) != (who.person.id, who.person.tenant):
            return "belongs_to_somebody_else"
        if credential.get("session") not in (None, who.session):
            return "of_another_session"
        if any(link.id in self.run.revoked for link in links):
            return "revoked"
        until = credential.get("expires")
        if not isinstance(until, int) or min(until, *(link.expires for link in links)) <= now:
            return "expired"
        return None


class EphemeralCredentials(Control):
    """An agent never reads a credential. It gets a reference, which only that agent can use, and only while the
    credential is in date and the agent keeps its permission. It is useless in a memory, a message or an answer."""

    id = "C15"
    version = "1"
    settings = Credentials

    def open(self, run: RunView, settings: Model) -> ControlSession:
        assert isinstance(settings, Credentials)
        return Vault(run, settings.arguments)


COMPONENTS = (EphemeralCredentials(),)
