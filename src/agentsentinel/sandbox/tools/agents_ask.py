def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    return {"result": {"asked": True}, "effects": [{"kind": "agent.message", "fields": args}]}
