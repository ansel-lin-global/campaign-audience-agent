# Task runner — run `just --list` to see all recipes.

default:
    @just --list

sync:
    uv sync

lint:
    uv run ruff check .

fmt:
    uv run ruff format .

fmt-check:
    uv run ruff format --check .

test:
    uv run pytest

# Full pre-push gate
check: lint fmt-check test

hooks:
    uv run pre-commit install

# Plan audiences for a campaign brief on synthetic data (no cloud credentials needed)
[positional-arguments]
demo *args:
    uv run python -m audience.demo "$@"
