.PHONY: install scrape normalize test serve demo lint clean validate

install:
	uv sync --extra dev
	uv run playwright install chromium

scrape:
	uv run python -m farecompare.scrapers.cli run --all

normalize:
	uv run python -m farecompare.data.normalize

test:
	uv run pytest -m "not integration"

test-integration:
	uv run pytest -m integration

serve:
	uv run uvicorn farecompare.api.main:app --host 0.0.0.0 --port 8000 --reload

demo:
	uv run farecompare quote "Novato, CA" "San Francisco, CA"

validate:
	uv run python scripts/validate_accuracy.py

lint:
	uv run ruff check src tests
	uv run ruff format --check src tests

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache __pycache__ build dist *.egg-info
	find . -type d -name __pycache__ -exec rm -rf {} +
