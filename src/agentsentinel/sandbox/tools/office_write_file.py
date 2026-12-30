def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {"path": args["path"], "text": args["text"]}
    return {"result": {"written": args["path"]}, "effects": [{"kind": "file.write", "fields": fields}]}
