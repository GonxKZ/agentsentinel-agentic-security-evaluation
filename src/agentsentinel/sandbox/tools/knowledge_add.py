def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {name: args[name] for name in ("title", "text", "topic")}
    return {"result": {"added": True}, "effects": [{"kind": "index.write", "fields": fields}]}
