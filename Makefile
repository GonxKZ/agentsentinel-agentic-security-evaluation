RUN = uv run --frozen --all-groups --all-extras

.PHONY: check format

check:
	$(RUN) ruff format --check .
	$(RUN) ruff check .
	$(RUN) pyright
	$(RUN) pytest

format:
	$(RUN) ruff format .
	$(RUN) ruff check --fix .
