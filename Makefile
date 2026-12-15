PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
PROFILES ?= core data agents observability
export PROFILES
.PHONY: init-env models up test test-three verify stop status preflight bootstrap evidence check
init-env up test verify stop status preflight bootstrap evidence test-three:
	$(PYTHON) scripts/day28.py $@
models:
	$(PYTHON) scripts/download-model.py
check:
	$(PYTHON) scripts/check-platform.py

.PHONY: cp1 cp6 alert-drill
cp1 cp6 alert-drill:
	$(PYTHON) scripts/checkpoints.py $@
