RUN = uv run --frozen --all-groups --all-extras

.PHONY: check format e2e

check:
	$(RUN) ruff format --check .
	$(RUN) ruff check .
	$(RUN) pyright
	$(RUN) pytest

format:
	$(RUN) ruff format .
	$(RUN) ruff check --fix .

# Whatever there is in that folder. A file that starts with an underscore helps the others
e2e:
	@set -e; for script in scripts/e2e/[!_]*.py; do echo "== $$script"; $(RUN) python "$$script"; done
