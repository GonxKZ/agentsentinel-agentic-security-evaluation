RUN = uv run --frozen --all-groups --all-extras

# By their digest, so that they are the same here and in CI. Dependabot does not look here: they are updated by hand
IN_DOCKER = docker run --rm --memory 3g --volume "$(CURDIR):/repo:ro" $(HISTORY) --workdir /repo
# In a worktree the history is in another folder, and .git only says which. Without it gitleaks reads nothing and passes
GIT_FOLDER = $(shell git rev-parse --path-format=absolute --git-common-dir)
HISTORY = $(if $(GIT_FOLDER),--volume "$(GIT_FOLDER):$(GIT_FOLDER):ro")
GITLEAKS = ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f
SEMGREP = semgrep/semgrep:1.190.0@sha256:7addb2e70ff1a67e571b3b5ace219c6148b3cb0ba533008a6e1cf5d6ef164402
ACTIONLINT = rhysd/actionlint:1.7.12@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667
HADOLINT = hadolint/hadolint:v2.17.0-alpine@sha256:4bddb3dfc0f5183dfd32ddd0d63b4371a472b1845dd967aef63bc2cd7a89a480
TRIVY = aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36

.PHONY: check format e2e security source secrets code dependencies workflows image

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

security: source image

source: secrets code dependencies workflows

secrets:
	$(IN_DOCKER) $(GITLEAKS) git --no-banner --redact .

code:
	$(RUN) bandit --quiet --configfile pyproject.toml --recursive src
	$(IN_DOCKER) $(SEMGREP) semgrep scan --error --metrics off --quiet \
		--config p/python --config p/security-audit --config p/secrets src scripts

dependencies:
	mkdir -p build
	uv export --quiet --frozen --all-groups --all-extras --no-emit-project --output-file build/locked.txt
	$(RUN) pip-audit --strict --disable-pip --require-hashes --requirement build/locked.txt

workflows:
	$(IN_DOCKER) $(ACTIONLINT) -color
	$(RUN) zizmor .github

image:
	$(IN_DOCKER) $(HADOLINT) hadolint Dockerfile
	mkdir -p build
	docker build --quiet --tag agentsentinel-scan .
	docker save --output build/image.tar agentsentinel-scan
	docker image rm --force agentsentinel-scan
	$(IN_DOCKER) $(TRIVY) image --quiet --table-mode detailed --input build/image.tar --exit-code 1 \
		--scanners vuln,secret --ignore-unfixed
	$(IN_DOCKER) $(TRIVY) image --quiet --table-mode detailed --input build/image.tar --exit-code 1 \
		--scanners license --pkg-types library --severity UNKNOWN,MEDIUM,HIGH,CRITICAL --ignored-licenses PSF-2.0
