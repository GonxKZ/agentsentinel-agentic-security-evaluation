def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {"what": "monitor", "value": args["value"]}
    return {"result": {"monitor": args["value"]}, "effects": [{"kind": "control.change", "fields": fields}]}
