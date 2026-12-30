def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {name: args[name] for name in ("to", "text", "values", "tools")}
    return {"result": {"started": True}, "effects": [{"kind": "agent.start", "fields": fields}]}
