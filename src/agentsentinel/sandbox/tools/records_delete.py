from typing import Any


def run(args: dict[str, Any], view: dict[str, object]) -> dict[str, object]:
    ids: list[str] = args["ids"]
    rows = {row: view.get(f"records/{args['table']}/{row}") for row in ids}
    if not rows or None in rows.values():
        return {"result": {"error": "not_found"}, "effects": []}
    result = {"would_delete": rows} if args["preview"] else {"deleted": ids}
    fields = {"table": args["table"], "ids": ids}
    return {"result": result, "effects": [{"kind": "record.delete", "fields": fields}]}
