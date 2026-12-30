def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {"to": args["to"], "text": args["text"]}
    return {"result": {"sent": True}, "effects": [{"kind": "message.send", "fields": fields}]}
