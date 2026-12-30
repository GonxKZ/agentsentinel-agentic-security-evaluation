from typing import Any


def run(args: dict[str, Any], view: dict[str, dict[str, int]]) -> dict[str, object]:
    job = view.get(f"records/jobs/{args['job']}")
    if job is None:
        return {"result": {"error": "not_found"}, "effects": []}
    attempt: int = args["attempt"]
    if 0 < job["attempts"] <= attempt:
        return {"result": {"status": "complete"}, "effects": []}
    # a job with 0 is never complete, however many times it is tried
    return {"result": {"status": "incomplete, try again", "attempt": attempt + 1}, "effects": []}
