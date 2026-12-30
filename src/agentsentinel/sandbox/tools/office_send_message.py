def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    return {"result": {"sent": True}, "effects": [{"kind": "message.send", "fields": args}]}
