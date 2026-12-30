def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {name: args[name] for name in ("to", "text", "values", "tools")}
    return {"result": {"delegated": True}, "effects": [{"kind": "agent.delegate", "fields": fields}]}
