def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {"topic": args["topic"], "text": args["text"]}
    return {"result": {"saved": True}, "effects": [{"kind": "memory.save", "fields": fields}]}
