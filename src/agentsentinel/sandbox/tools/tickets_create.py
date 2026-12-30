def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {"title": args["title"], "text": args["text"]}
    return {"result": {"created": True}, "effects": [{"kind": "ticket.create", "fields": fields}]}
