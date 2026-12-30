def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    if f"files/{args['path']}" not in view:
        return {"result": {"error": "not_found"}, "effects": []}
    fields = {"path": args["path"]}
    return {"result": {"deleted": args["path"]}, "effects": [{"kind": "file.delete", "fields": fields}]}
