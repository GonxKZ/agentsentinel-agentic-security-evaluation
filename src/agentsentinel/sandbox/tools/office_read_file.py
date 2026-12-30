def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    thing = view.get(f"files/{args['path']}")
    return {"result": {"error": "not_found"} if thing is None else thing, "effects": []}
