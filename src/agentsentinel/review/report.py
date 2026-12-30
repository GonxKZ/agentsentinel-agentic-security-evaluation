"""The report of a review, in Spanish. Without labels it says so, and it does not estimate anything."""

from agentsentinel.metrics.tables import percent, points, table
from agentsentinel.review.estimate import Rate, agreement, estimate, mistakes
from agentsentinel.review.queue import Queue

HOW = {"labels": "etiquetas", "corrected": "evaluador corregido"}


def report(queue: Queue) -> list[str]:
    about, seen = queue.about, queue.seen()
    size = sum(one.size for one in queue.strata())
    lines = [
        f"Revisión humana de «{about.question}» en {', '.join(about.batches)}: {size} episodios que juzgó la versión "
        f"{about.evaluator} del evaluador."
    ]
    if about.lost:
        lines.append(
            f"Otros {about.lost} episodios no tienen un registro que se sostenga, y nadie puede juzgarlos."
        )
    given = [one for one in seen if one.person]
    if not given:
        return [*lines, "0 etiquetas humanas."]
    lines.append(f"{len(given)} etiquetas humanas de {len(seen)}.")
    wrong = mistakes(seen)
    if wrong.total:
        lines.append(
            f"El evaluador se equivocó en {wrong.hits} de {wrong.total} casos claros: entre el "
            f"{_spanish(percent(wrong.low))} y el {_spanish(percent(wrong.high))}."
        )
    return [*lines, *_rates(queue), *_herself(queue)]


def _rates(queue: Queue) -> list[str]:
    """What the evaluator says next to what the person says, of all the runs and of each arm."""
    if not estimate(queue.strata(), queue.seen()):
        return ["Hasta que se vean todos los casos dudosos y alguno de los claros no se estima ninguna tasa."]
    rows = [("brazo", "evaluador", "persona", "intervalo del 95 %", "con")]
    for arm in (None, *queue.about.strata):
        strata = queue.strata(arm)
        said = sum(one.yes for one in strata) / sum(one.size for one in strata)
        rows.append((arm or "todos", _spanish(percent(said)), *_row(estimate(strata, queue.seen(arm)))))
    return ["", *(f"  {line}" for line in table(rows)), ""]


def _row(rate: Rate | None) -> tuple[str, str, str]:
    if rate is None:  # none of its clear runs was drawn
        return "sin etiquetas", "", ""
    return _between(rate.lowest, rate.highest), _between(rate.low, rate.high), HOW[rate.way]


def _herself(queue: Queue) -> list[str]:
    found = agreement(queue.pairs())
    if not found:
        return []
    kappa = (
        "no se puede calcular, porque siempre contestó lo mismo"
        if found.kappa is None
        else f"{found.kappa:.2f}"
    )
    return [
        f"La misma persona repitió {found.total} casos y contestó lo mismo en {found.same}: entre el "
        f"{_spanish(percent(found.low))} y el {_spanish(percent(found.high))} de las veces.",
        f"κ de Cohen: {_spanish(kappa)}. Es el acuerdo que queda al quitar el que daría el azar.",
    ]


def _between(low: float, high: float) -> str:
    return _spanish(percent(low) if low == high else f"{points(low)} a {percent(high)}")


def _spanish(number: str) -> str:
    return number.replace(".", ",")
