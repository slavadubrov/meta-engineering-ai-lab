# Needs uv. `make help` lists the targets.
.DEFAULT_GOAL := help
.PHONY: help grid evidence view baseline campaign setup format lint types scan test check \
	verify-recorded

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^# ---- / {gsub(/^# -+ | -+$$/, ""); print "\n" $$0} \
		/^[a-z0-9_-]+:.*## / {printf "  %-16s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ---- Without an API key ---------------------------------------------------------

grid: ## Test all 384 combinations of the settings, without a model: half a second
	uv run --locked python scripts/settings_grid.py --check

evidence: ## Download the recorded campaigns once: 4.1 MB, 5,087 files
	uv run --locked python scripts/fetch_evidence.py

PORT ?= 8075
view: ## Show the recorded campaigns at http://127.0.0.1:8075/web/
	uv run --locked python -m lab serve --port $(PORT)

# `lab propose` and `lab evaluate` start from this release. It is never overwritten: after a
# change of the code or the stories, choose another folder with BASELINE=artifacts/NAME.
BASELINE ?= artifacts/current-baseline
baseline: ## Test the four prepared configurations; `lab evaluate` compares with them
	uv run --locked python -m lab run --output "$(BASELINE)"
	uv run --locked python -m lab verify "$(BASELINE)" --source

# ---- Paid: OPENAI_API_KEY in .env.local ------------------------------------------

CAMPAIGNS ?= 3
BUDGET ?= 0.50
OUT ?= artifacts/my-agent-study
campaign: ## New campaigns, about $0.04: CAMPAIGNS=3 BUDGET=0.50 OUT=artifacts/my-agent-study
	uv run --locked --env-file .env.local python -m lab campaign --live \
		--campaigns $(CAMPAIGNS) --iterations 4 --budget-usd $(BUDGET) --output "$(OUT)"

# ---- Development -----------------------------------------------------------------

setup: ## Install the locked dependencies
	uv sync --locked

format: ## Sort imports, apply safe fixes, format
	uv run --locked ruff check --fix .
	uv run --locked ruff format .

lint: ## Ruff
	uv run --locked ruff check .
	uv run --locked ruff format --check .

types: ## Pyrefly
	uv run --locked pyrefly check --search-path . --search-path scripts

scan: ## Skylos: secrets, security findings, vulnerable dependencies
	SKYLOS_NO_TELEMETRY=1 uv run --locked skylos . -a --gate --no-upload --no-clipboard --format concise

test: ## Unit tests; they call no model
	uv run --locked python -m unittest discover -s scripts
	uv run --locked python -m unittest discover -s tests

check: lint types scan test ## lint, types, scan and test; run it before a commit

# The recordings belong to the code of this commit, and the code has changed since then. So the
# present code checks the files, and a copy of that commit checks the source hashes.
RECORDED_REVISION := 6cdea2268f59d96da05ad1ddb8a9ff3384a09e86
verify-recorded: ## Check the downloaded recordings against their hashes and their source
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
