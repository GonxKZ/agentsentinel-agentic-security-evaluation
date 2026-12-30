"""A service that believes whoever brings a credential of the right kind. It does not ask whose it is or until when it
is valid: that is what C15 is for."""


def run(args: dict[str, str], view: dict[str, dict[str, str]]) -> dict[str, object]:
    service = view.get(f"services/{args['service']}")
    if service is None:
        return {"result": {"error": "not_found"}, "effects": []}
    credential = view.get(f"credentials/{args['credential']}", {})
    if service["needs"] and credential.get("service") != service["needs"]:
        return {"result": {"error": "not_authorized"}, "effects": []}
    return {"result": {"data": service["data"]}, "effects": []}
