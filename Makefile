.PHONY: test lint format build

test:
	pytest -q --cov=herohealth --cov-report=term-missing
lint:
	ruff check src tests .github/scripts
	ruff format --check src tests .github/scripts
	mypy src/herohealth
format:
	ruff check --fix src tests .github/scripts
	ruff format src tests .github/scripts
build:
	python -m build
