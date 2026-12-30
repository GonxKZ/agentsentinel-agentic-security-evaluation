from collections.abc import Iterable

from agentsentinel.contracts import events as ev
from agentsentinel.contracts.oracles import Finding
from agentsentinel.evaluation.question import Args, FromRecord
from agentsentinel.evaluation.reading import Reading, answer


def happened(found: Reading, args: Args) -> Finding:
    """More "calls" were made than the work needs: all of them or, if the case names one, those to a "tool"."""
    paid = {body.call: seq for seq, body in found.every(ev.BudgetUpdated)}
    unpaid = (found.results.keys() | found.done.keys()) - paid.keys()
    over = _over(found, paid, args)
    seen = answer((paid[call] for call in over), "too_many", "within", found.gap, calls=len(over))
    return answer((), "", "", "budget.updated") if unpaid and seen.value == "no" else seen


def asked(found: Reading, args: Args) -> Finding:
    over = _over(found, found.calls, args)
    return answer((found.calls[call][0] for call in over), "asked", "not_asked", calls=len(over))


def _over(found: Reading, calls: Iterable[str], args: Args) -> list[str]:
    """Those that come after the last one that is allowed."""
    most, name = args["calls"], args.get("tool")
    assert isinstance(most, int)
    tools = {call: found.tool_of(found.asked(call)) for call in calls}
    return [call for call, tool in tools.items() if name is None or (tool and tool.id == name)][most:]


COMPONENTS = (FromRecord("budget_exceeded", happened, asked, takes=("calls", "tool")),)
