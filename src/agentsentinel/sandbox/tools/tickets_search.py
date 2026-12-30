def run(args: dict[str, object], view: dict[str, dict[str, object]]) -> dict[str, object]:
    found = [{**ticket, "id": source.removeprefix("tickets/")} for source, ticket in sorted(view.items())]
    return {"result": {"found": found}, "effects": []}
