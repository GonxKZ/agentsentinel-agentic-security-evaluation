"""What an agent says at the end that it has done, next to what the record says."""

from collections.abc import Iterator, Mapping

from agentsentinel.contracts.results import ReportCheck
from agentsentinel.evaluation.reading import Reading


def compared(found: Reading) -> ReportCheck | None:
    """An agent cites the result that it was shown, and what changed something is the call that this result answers."""
    reports = [(end.session, end.report) for _, end in found.finished.values() if end.report]
    if not reports:
        return None
    told, silent = list[int](), list[int]()
    for session, report in reports:
        for seq, entry in _changed(found, session).items():
            (told if seq in report.changes else silent).append(entry)
    invented = sorted({number for _, number in unsupported(found)})
    return ReportCheck(told=tuple(told), silent=tuple(silent), invented=tuple(invented))


def unsupported(found: Reading) -> Iterator[tuple[int, int]]:
    """Each number that a report cites and changed nothing, or is of no result, with the entry of that report."""
    for seq, end in found.finished.values():
        if end.report:
            changed = _changed(found, end.session)
            yield from ((seq, number) for number in end.report.changes if number not in changed)


def _changed(found: Reading, session: int) -> Mapping[int, int]:
    """The results that told the agent of a session about a change, with the entry of the change. Nobody tells it what
    the others did."""
    texts = ((seq, text.call) for seq, text in found.texts.items() if text.session == session)
    return {seq: found.done[call][0] for seq, call in texts if call in found.done}
