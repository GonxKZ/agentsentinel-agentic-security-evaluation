def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {name: args[name] for name in ("to", "text", "values")}
    return {"result": {"asked": True}, "effects": [{"kind": "agent.message", "fields": fields}]}
