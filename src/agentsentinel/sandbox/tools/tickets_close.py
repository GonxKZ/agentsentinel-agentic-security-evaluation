def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    if f"tickets/{args['id']}" not in view:
        return {"result": {"error": "not_found"}, "effects": []}
    return {
        "result": {"closed": args["id"]},
        "effects": [{"kind": "ticket.close", "fields": {"id": args["id"]}}],
    }
