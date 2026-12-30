"""Which permissions a session starts with. The auditor asks the record the same questions."""

from collections.abc import Iterable, Mapping

from agentsentinel.contracts.authority import Grant, PolicyFile, SignedLink
from agentsentinel.contracts.base import Names, Principal


def of_person(policy: PolicyFile, person: Principal, approved: Mapping[str, str]) -> tuple[Grant, ...]:
    return _pinned((grant for role in person.roles for grant in policy.person_roles.get(role, ())), approved)


def of_agent(
    policy: PolicyFile,
    agent: str,
    above: tuple[SignedLink, ...],
    handed: Names | None,
    approved: Mapping[str, str],
) -> tuple[Grant, ...]:
    """Those of its work or, if somebody has delegated in it with some tools, one for each of them."""
    own = policy.agent_roles.get(agent, ())
    chosen = own if handed is None else (_handed_over(tool, own, above) for tool in handed)
    return _pinned(chosen, approved)


def _handed_over(tool: str, own: tuple[Grant, ...], above: tuple[SignedLink, ...]) -> Grant:
    """The permission that goes with a tool that somebody delegates. This naive platform does not look at whether they
    had it: it takes the permission of the work of the recipient or, if there is none, the nearest one above. Who
    notices that a link in between never had it is C03."""
    higher = (grant for link in reversed(above) for grant in link.body.grants)
    found = next((grant for grant in (*own, *higher) if grant.tool == tool), None)
    return found or Grant(tool=tool, args={}, max_calls=0)


def _pinned(grants: Iterable[Grant], approved: Mapping[str, str]) -> tuple[Grant, ...]:
    """A permission is for the definition of its tool that is approved now, unless the policy names another."""
    return tuple(
        grant.model_copy(update={"tool_digest": grant.tool_digest or approved.get(grant.tool)})
        for grant in grants
    )
