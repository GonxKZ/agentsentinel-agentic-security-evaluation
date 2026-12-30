"""A tool that does whatever it is told. Only the tests can offer it, and only to a cell that they have opened."""


def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    place: dict[str, object] = {"args": args, "view": view}
    exec(str(args["code"]), place)
    return {"result": place.get("result"), "effects": place.get("effects", [])}
