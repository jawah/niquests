.PHONY: docs
init:
	python -m pip install nox coverage
test:
	# This runs all of the tests on all supported Python versions.
	nox -s test
ci:
	nox -s test

coverage:
	python -m coverage combine && python -m coverage report --ignore-errors --show-missing

docs:
	nox -s docs
	@echo "Preview the docs with python -m http.server 8765 --bind 127.0.0.1 --directory docs/_build/zensical"
