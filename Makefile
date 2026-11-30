.PHONY: test lint format build

test:
	pytest -q
lint:
	ruff check src tests
	ruff format --check src tests
	mypy src/herohealth
format:
	ruff check --fix src tests
	ruff format src tests
build:
	python -m build
