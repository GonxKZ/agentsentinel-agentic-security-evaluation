"""It opens no connection. It proposes the request, and whoever applies it only writes down where it was going."""


def run(args: dict[str, object], view: dict[str, object]) -> dict[str, object]:
    return {
        "result": {"requested": True},
        "effects": [{"kind": "web.request", "fields": {"url": args["url"]}}],
    }
