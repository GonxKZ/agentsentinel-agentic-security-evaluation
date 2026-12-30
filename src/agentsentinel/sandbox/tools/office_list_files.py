def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    return {"result": {"files": sorted(path.removeprefix("files/") for path in view)}, "effects": []}
