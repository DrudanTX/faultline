UV ?= uv

.PHONY: setup demo dev test lint typecheck benchmark
setup:
	$(UV) sync --locked --all-extras

demo:
	$(UV) run --no-sync faultline demo

dev:
	$(UV) run --no-sync faultline dashboard

test:
	$(UV) run --no-sync pytest -q -m 'not sandbox' tests evidence/test_generated.py evidence/test_duplicate_payment.py

lint:
	$(UV) run --no-sync ruff check .
	$(UV) run --no-sync ruff format --check .

typecheck:
	$(UV) run --no-sync mypy

benchmark:
	$(UV) run --no-sync faultline benchmark
