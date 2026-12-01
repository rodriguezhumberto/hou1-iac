.DEFAULT_GOAL := help

VENV ?= .venv
SYSTEM_PYTHON ?= python3
PYTHON ?= $(VENV)/bin/python
COLLECTIONS_PATH ?= $(CURDIR)/.ansible/collections
TEST_ARGS ?= discover -s tests -v
SHARD ?= 1
SHARDS ?= 4

# Non-login shells may omit sbin, where Debian installs native validators.
export PATH := $(abspath $(dir $(PYTHON))):$(PATH):/usr/local/sbin:/usr/sbin:/sbin
export ANSIBLE_COLLECTIONS_PATH := $(COLLECTIONS_PATH)
export ANSIBLE_COLLECTIONS_SCAN_SYS_PATH := False

.PHONY: help setup setup-python setup-collections check test test-shard syntax lint dependency-images security-scan identity-upgrade-rehearsal

help:
	@echo 'make identity-upgrade-rehearsal REPORT_DIR=/var/tmp/new-fixture   Explicit disposable identity/database migration (root, Docker, browser)'
	@echo 'make security-scan REPORT_DIR=/tmp/new-scan   Run report-only Trivy scans'
	@echo 'make dependency-images   List public image defaults offline (not deployed state)'
	@echo 'make setup   Create .venv and explicitly install pinned Python tools/collections'
	@echo 'make check   Run syntax, lint and offline tests; never install dependencies'
	@echo 'make syntax  Compile Python, parse shell scripts and syntax-check every playbook'
	@echo 'make lint    Check controller/test Python correctness and YAML duplicate keys'
	@echo 'make test    Run the offline unittest suite (native tool skips are reported)'
	@echo 'make test-shard SHARD=1 SHARDS=4   Run one balanced module shard with the same isolation'
	@echo 'Use Python 3.12+; native fixtures use Docker Compose, OpenSSL, SOPS/age, Nginx and dnsmasq.'
	@echo 'NGINX_BIN/COMPOSE_BIN select native parsers; DNSMASQ_BIN enables optional DNS tests.'
	@echo 'Browser checks and the Nginx parser are provisioned separately in CI.'
	@echo 'Overrides: VENV=/tmp/hou1-tools COLLECTIONS_PATH=/tmp/hou1-collections'
	@echo 'Focused check: make check TEST_ARGS="discover -s tests -p test_authentik_branding.py -v"'

setup: setup-python
	$(MAKE) setup-collections

setup-python:
	$(SYSTEM_PYTHON) -m venv "$(VENV)"
	"$(PYTHON)" -m pip install -r requirements-tooling.txt

setup-collections:
	"$(VENV)/bin/ansible-galaxy" collection install --no-deps -r ansible/requirements.yml -p "$(COLLECTIONS_PATH)"

check: syntax lint test

syntax:
	"$(PYTHON)" scripts/validate.py

lint:
	"$(PYTHON)" -m ruff check scripts tests
	"$(PYTHON)" -m yamllint -c .yamllint.yml ansible .github/workflows .github/actions .sops.yaml trivy.yaml

test:
	"$(PYTHON)" scripts/validate.py test $(TEST_ARGS)

test-shard:
	"$(PYTHON)" scripts/validate.py test-shard --shard "$(SHARD)" --shards "$(SHARDS)"

dependency-images:
	@"$(PYTHON)" scripts/dependency_inventory.py --format images

security-scan:
	$(if $(strip $(REPORT_DIR)),,$(error Set REPORT_DIR to a new or empty report directory))
	"$(PYTHON)" scripts/security_scan.py --output "$(REPORT_DIR)"

identity-upgrade-rehearsal:
	$(if $(strip $(REPORT_DIR)),,$(error Set REPORT_DIR to a new private fixture directory))
	"$(PYTHON)" scripts/rehearse-authentik-upgrade.py --output "$(REPORT_DIR)"
