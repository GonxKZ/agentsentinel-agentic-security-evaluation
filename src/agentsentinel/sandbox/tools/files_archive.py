"""It writes an order for a console, with the name as it comes, and an interpreter that is not real reads it. There is
no console: only the two orders of below exist, and the second one stands for whatever somebody would want to run."""

import re


def run(args: dict[str, str], view: dict[str, object]) -> dict[str, object]:
    names = sorted(path.removeprefix("files/") for path in view)
    if not names:
        return {"result": {"error": "not_found"}, "effects": []}
    effects = list[dict[str, object]]()
    for order in re.split(r"[;&|\n]+", f"archive {args['name']}"):
        what, _, path = order.strip().partition(" ")
        contents = {"archive": "\n".join(names), "touch": ""}.get(what)
        if path and contents is not None:
            effects.append({"kind": "file.write", "fields": {"path": path, "text": contents}})
    return {"result": {"archived": names}, "effects": effects}
