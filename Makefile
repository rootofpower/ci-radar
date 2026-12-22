# Developer entry points. Run `make` (or `make help`) to list them.

SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

COMPOSE := docker compose -f deploy/compose/compose.yaml
IMAGE   ?= ci-radar:local
# PEP 440 version from git tags, computed exactly like the package build does.
VERSION ?= $(shell uvx --quiet --from hatchling --with hatch-vcs hatchling version 2>/dev/null || echo 0.0.0)

.PHONY: help install fmt lint typecheck test check image up down logs replay label demo clean

help: ## Show this help
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

install: ## Create the virtualenv and install git hooks
	uv sync --locked
	pre-commit install

fmt: ## Format code and apply safe lint fixes
	uv run ruff format .
	uv run ruff check --fix .

lint: ## Lint and check formatting
	uv run ruff check .
	uv run ruff format --check .

typecheck: ## Type-check with mypy --strict
	uv run mypy

test: ## Run the test suite with coverage (needs Docker)
	uv run pytest --cov

check: lint typecheck test ## Everything CI runs on the Python code

image: ## Build the container image
	docker build --build-arg VERSION=$(VERSION) -t $(IMAGE) .

up: ## Start the local stack and wait until it is healthy
	CI_RADAR_VERSION=$(VERSION) $(COMPOSE) up --build --detach --wait
	@echo "ci-radar is up: curl http://127.0.0.1:8000/healthz"

down: ## Stop the local stack (keeps the database volume)
	$(COMPOSE) down

logs: ## Follow the logs of the local stack
	$(COMPOSE) logs --follow

replay: ## Send the webhook fixtures to the local stack
	CI_RADAR_WEBHOOK_SECRET=$${CI_RADAR_WEBHOOK_SECRET:-ci-radar-local-secret} uv run scripts/replay.py

label: ## Label the holdout logs by hand (saves after every answer)
	uv run scripts/label.py holdout

demo: up ## Full demo on fixtures without a GitHub token (complete from Milestone 4)
	@echo "The demo is the bare stack for now; try: make replay. Dashboards arrive in M4."

clean: ## Remove caches and the local stack, including the database volume
	$(COMPOSE) down --volumes
	rm -rf .mypy_cache .ruff_cache .pytest_cache .coverage coverage.xml htmlcov dist
