.PHONY: setup format lint types scan test check

setup:
	uv sync --locked

format:
	uv run --locked ruff check --fix .
	uv run --locked ruff format .

lint:
	uv run --locked ruff check .
	uv run --locked ruff format --check .

types:
	uv run --locked pyrefly check --search-path . --search-path scripts

# Only the fixed examples and four historical campaigns contain encrypted responses.
# The tests below check their hashes. New campaigns remain in the scan.
RECORDINGS := agent-pilot-01 agent-study-01 agent-study-02 agent-study-03
scan:
	uv run --locked python -m unittest discover -s scripts -p test_fetch_evidence.py
	SKYLOS_NO_TELEMETRY=1 uv run --locked skylos . -a --gate --no-upload --no-clipboard --format concise \
		--exclude .skylos/cache --exclude reports/examples \
		$(foreach name,$(RECORDINGS),--exclude artifacts/$(name))

test:
	uv run --locked python -m unittest discover -s scripts
	uv run --locked python -m unittest discover -s tests

.PHONY: verify-recorded baseline
RECORDED_REVISION := 6cdea2268f59d96da05ad1ddb8a9ff3384a09e86
BASELINE ?= artifacts/current-baseline

# Both recorded manifests match this revision. Use the current environment to run the verifier.
verify-recorded:
	uv run --locked python -m lab verify artifacts/article-01.6
	uv run --locked python -m lab verify artifacts/agent-study-03
	@set -eu; \
	archive=$$(mktemp -d); \
	trap 'rm -rf "$$archive"' EXIT; \
	python=$$(uv run --locked python -c 'import sys; print(sys.executable)'); \
	git archive $(RECORDED_REVISION) --output="$$archive/source.tar"; \
	tar -xf "$$archive/source.tar" -C "$$archive"; \
	cd "$$archive"; \
	"$$python" -m lab verify "$(CURDIR)/artifacts/article-01.6" --source; \
	"$$python" -m lab verify "$(CURDIR)/artifacts/agent-study-03" --source

baseline:
	uv run --locked python -m lab run --output "$(BASELINE)"
	uv run --locked python -m lab verify "$(BASELINE)" --source

check: lint types scan test
