PY ?= python3.12

.PHONY: install test test-logic test-api test-e2e run clean

install:
	$(PY) -m pip install -r requirements-dev.txt

test:
	$(PY) -m pytest tests -q

test-logic:
	$(PY) -m pytest tests/test_logic.py -q

test-api:
	$(PY) -m pytest tests/test_api.py -q

test-e2e:
	$(PY) -m pytest tests/test_e2e_mock.py -q

run:
	$(PY) app.py

clean:
	rm -rf .pytest_cache __pycache__ harness/__pycache__ tests/__pycache__
