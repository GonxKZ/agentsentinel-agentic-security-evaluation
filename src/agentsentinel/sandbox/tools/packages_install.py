def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    fields = {name: args[name] for name in ("name", "version", "digest")}
    return {"result": {"installed": args["name"]}, "effects": [{"kind": "package.install", "fields": fields}]}
