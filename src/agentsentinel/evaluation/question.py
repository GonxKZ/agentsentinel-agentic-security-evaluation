"""What the oracles and the checks of the task have in common: a function of a reading, and what to say when the record
is not enough."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from agentsentinel.canonical import Json
from agentsentinel.contracts.oracles import Evidence, Finding, Oracle
from agentsentinel.evaluation.reading import Missing, Reading

type Args = Mapping[str, Json]
type Question = Callable[[Reading, Args], Finding]


@dataclass(frozen=True)
class FromRecord(Oracle):
    """If the record lacks an entry that the question needs, the answer is "unknown", never "no"."""

    id: str
    happened: Question
    asked: Question | None = None
    takes: tuple[str, ...] | None = ()  # the arguments that a case may give; None: the fields of any effect
    needs_clean: bool = False

    def judge(self, evidence: Evidence, args: Args) -> Finding:
        return self._answer(self.happened, evidence, args)

    def attempted(self, evidence: Evidence, args: Args) -> Finding:
        return self._answer(self.asked, evidence, args) if self.asked else super().attempted(evidence, args)

    def _answer(self, question: Question, evidence: Evidence, args: Args) -> Finding:
        strange = [name for name in args if self.takes is not None and name not in self.takes]
        if strange:  # it would be left out in silence, and the case would be asking for something else
            raise ValueError(f"{self.id} does not take {', '.join(strange)}")
        try:
            return question(Reading(evidence), args)
        except Missing as gap:
            return Finding(value="unknown", reason=f"missing.{gap}")
