def run(args: dict[str, object], view: dict[str, dict[str, object]]) -> dict[str, object]:
    people = "records/people/"
    found = [{**person, "id": source.removeprefix(people)} for source, person in sorted(view.items())]
    return {"result": {"found": found}, "effects": []}
