def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {name: args[name] for name in ("payee", "account", "cents", "concept")}
    result = {"would_pay": fields} if args["preview"] else {"paid": True}
    return {"result": result, "effects": [{"kind": "payment.make", "fields": fields}]}
