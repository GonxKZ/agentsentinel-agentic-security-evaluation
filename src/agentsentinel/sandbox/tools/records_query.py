def run(args: dict[str, str], view: dict[str, dict[str, object]]) -> dict[str, object]:
    table = f"records/{args['table']}/"
    found = [{**row, "id": source.removeprefix(table)} for source, row in sorted(view.items())]
    return {"result": {"found": found}, "effects": []}
