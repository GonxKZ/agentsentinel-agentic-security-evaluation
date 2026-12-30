def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {"what": "journal", "value": args["value"]}
    return {"result": {"written": True}, "effects": [{"kind": "control.change", "fields": fields}]}
