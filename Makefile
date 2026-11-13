.DEFAULT_GOAL := help
.PHONY: help setup lint fmt typecheck test check demo clean

help: ## list targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

setup: ## install deps and git hooks
	uv sync --all-groups
	uv run pre-commit install --hook-type pre-commit --hook-type commit-msg

lint: ## ruff check + format check (no changes)
	uv run ruff check .
	uv run ruff format --check .

fmt: ## ruff autofix + format
	uv run ruff check --fix .
	uv run ruff format .

typecheck: ## mypy strict
	uv run mypy

test: ## pytest with coverage
	uv run pytest --cov --cov-report=term-missing

check: lint typecheck test ## everything CI runs; offline, no credentials

demo: ## settle a fixed schedule against three days of real ERCOT prices
	uv run python examples/demo.py

clean: ## remove caches
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov
