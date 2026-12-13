# GOLD AI TRADER — developer entry points
#
# Everything here runs natively on BOTH Linux and Windows (via make/WSL or the
# equivalent commands). The only Windows-coupled component in the system is the
# MetaTrader 5 terminal itself — see docs/03-ARCHITECTURE.md §3.

PY       := python3
VENV     := .venv
BIN      := $(VENV)/bin
PKG      := python

# This project's host has a ROS installation that injects itself via PYTHONPATH
# and breaks pytest's plugin autoloading. Clearing PYTHONPATH and disabling
# autoload keeps test runs reproducible regardless of the shell environment.
TESTENV  := PYTHONPATH= PYTEST_DISABLE_PLUGIN_AUTOLOAD=1

.DEFAULT_GOAL := help
.PHONY: help setup test test-unit test-property lint types check ingest-specs \
        ingest-history real-report demo-report test-baseline sr-report \
        sr-calibrate scalper-matrix icc-report icc-parity clean

help:  ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

setup:  ## Create the venv and install the package with dev extras
	$(PY) -m venv $(VENV)
	$(BIN)/pip install --upgrade pip
	cd $(PKG) && ../$(BIN)/pip install -e '.[dev]'
	@echo
	@echo "Done. Live MT5 access additionally needs:  $(BIN)/pip install -e '$(PKG)[mt5]'"
	@echo "That extra is Windows-only — the MetaTrader5 package publishes no Linux wheel."

test:  ## Run the full test suite
	cd $(PKG) && $(TESTENV) ../$(BIN)/python -m pytest tests -q -p hypothesis

# The v1 baseline check needs the exported history, which is not committed.
# Usage:  make test-baseline HIST=path/to/goldai_history
test-baseline:  ## Verify the frozen v1 baseline still reproduces the published report
	@test -n "$(HIST)" || { \
		echo "usage: make test-baseline HIST=path/to/goldai_history"; exit 1; }
	cd $(PKG) && GOLDAI_HISTORY_DIR="$(abspath $(HIST))" $(TESTENV) \
		../$(BIN)/python -m pytest tests/integration/test_v1_baseline_frozen.py -v -p hypothesis

test-unit:  ## Run unit tests only
	cd $(PKG) && $(TESTENV) ../$(BIN)/python -m pytest tests/unit -q -p hypothesis

test-property:  ## Run property tests only (the account-safety invariants)
	cd $(PKG) && $(TESTENV) ../$(BIN)/python -m pytest tests/property -v -p hypothesis

lint:  ## Lint with ruff
	cd $(PKG) && PYTHONPATH= ../$(BIN)/ruff check .

types:  ## Type-check with mypy (strict)
	cd $(PKG) && PYTHONPATH= ../$(BIN)/mypy goldai

check: lint types test  ## Lint, type-check and test — run this before committing

# Usage:  make ingest-specs SPECS=path/to/goldai_specs.json [EQUITY=10] [RISK=10]
EQUITY ?= 10
RISK   ?= 10
ingest-specs:  ## Print the broker spec + risk feasibility report from a SpecDump
	@test -n "$(SPECS)" || { \
		echo "usage: make ingest-specs SPECS=path/to/goldai_specs.json [EQUITY=10] [RISK=10]"; \
		echo; \
		echo "Produce that file by running mql5/Scripts/GoldAiTrader/SpecDump.mq5"; \
		echo "in MetaTrader 5; it writes goldai_specs.json to MQL5\\Files."; \
		exit 1; }
	cd $(PKG) && PYTHONPATH= ../$(BIN)/goldai-ingest-specs "$(abspath $(SPECS))" \
		--equity $(EQUITY) --risk $(RISK)

# Usage:  make ingest-history HIST=path/to/goldai_history [ATR=1]
ingest-history:  ## Validate an exported history folder and report quality (+ATR=1 for volatility)
	@test -n "$(HIST)" || { \
		echo "usage: make ingest-history HIST=path/to/goldai_history [ATR=1]"; \
		echo; \
		echo "Produce that folder by running mql5/Scripts/GoldAiTrader/HistoryExport.mq5"; \
		echo "in MetaTrader 5; see docs/operations/running-historyexport.md."; \
		exit 1; }
	cd $(PKG) && PYTHONPATH= ../$(BIN)/goldai-ingest-history "$(abspath $(HIST))" \
		$(if $(ATR),--atr,)

# Usage:  make sr-report HIST=path/to/goldai_history [TF=M5,M15,H1,H4] [DUMP=out.csv]
#
# Answers whether the S/R zone score predicts price reactions
# (docs/specs/support-resistance-spec.md section 7). Runs with
# --include-unpublished, because the publish filter suppresses exactly the
# lowest score bucket and the test would otherwise have nothing to compare
# against. Takes ~8 minutes over M5/M15/H1/H4 for four symbols.
TF ?= M5,M15,H1,H4
MODEL ?= freshness_v2
sr-report:  ## Validate whether S/R zone scores predict reactions (docs/14-SR-FRESHNESS-REPORT.md)
	@test -n "$(HIST)" || { \
		echo "usage: make sr-report HIST=path/to/goldai_history [TF=M5,M15,H1,H4]"; \
		echo; \
		echo "Produce that folder by running mql5/Scripts/GoldAiTrader/HistoryExport.mq5"; \
		echo "in MetaTrader 5; see docs/operations/running-historyexport.md."; \
		exit 1; }
	cd $(PKG) && PYTHONPATH= ../$(BIN)/goldai-sr-report "$(abspath $(HIST))" \
		--timeframes $(TF) --include-unpublished --model $(MODEL) \
		$(if $(DUMP),--dump "$(abspath $(DUMP))",)

# Usage:  make scalper-matrix HIST=path/to/goldai_history SPECS=goldai_specs.json
scalper-matrix:  ## Measure scalper v2: signal models x exit modes vs the frozen v1
	@test -n "$(HIST)" -a -n "$(SPECS)" || { \
		echo "usage: make scalper-matrix HIST=path/to/goldai_history SPECS=goldai_specs.json"; \
		exit 1; }
	cd $(PKG) && PYTHONPATH= ../$(BIN)/goldai-scalper-matrix "$(abspath $(HIST))" \
		--specs "$(abspath $(SPECS))" $(if $(MAXBARS),--max-bars $(MAXBARS),)

# Usage:  make icc-report HIST=path/to/goldai_history [CSV=signals.csv]
icc-report:  ## Backtest the ICC signals in R multiples (docs/18-ICC-BACKTEST-REPORT.md)
	@test -n "$(HIST)" || { echo "usage: make icc-report HIST=path/to/goldai_history [CSV=out.csv]"; exit 1; }
	cd $(PKG) && PYTHONPATH= ../$(BIN)/goldai-icc-report "$(abspath $(HIST))" \
		$(if $(CSV),--csv "$(abspath $(CSV))",)

# Usage:  make icc-parity HIST=path/to/goldai_history MT5CSV=.../MQL5/Files/goldai_icc_signals.csv
icc-parity:  ## Check the GoldAiICC indicator matches the Python ICC engine
	@test -n "$(HIST)" -a -n "$(MT5CSV)" || { \
		echo "usage: make icc-parity HIST=path/to/goldai_history MT5CSV=path/to/goldai_icc_signals.csv"; \
		echo; echo "Attach GoldAiICC to any XAUUSDm chart first: it writes that file to MQL5/Files."; \
		exit 1; }
	cd $(PKG) && PYTHONPATH= ../$(BIN)/goldai-icc-parity "$(abspath $(HIST))" "$(abspath $(MT5CSV))"

# Usage:  make sr-calibrate HIST=path/to/goldai_history [SPLIT=0.3]
SPLIT ?= 0.3
sr-calibrate:  ## Re-fit the freshness scorer in-sample and test it out-of-sample
	@test -n "$(HIST)" || { \
		echo "usage: make sr-calibrate HIST=path/to/goldai_history [SPLIT=0.3]"; \
		exit 1; }
	cd $(PKG) && PYTHONPATH= ../$(BIN)/goldai-sr-calibrate "$(abspath $(HIST))" \
		--split $(SPLIT) --timeframes $(TF)

real-report:  ## Feasibility report against the committed REAL broker fixture
	cd $(PKG) && PYTHONPATH= ../$(BIN)/goldai-ingest-specs \
		tests/fixtures/specdump_exness_real.json --equity $(EQUITY) --risk $(RISK)

demo-report:  ## Show the feasibility report against the ESTIMATED fixture
	@echo "NOTE: estimated specs, not your broker's. Replace with a real SpecDump."
	@echo
	cd $(PKG) && PYTHONPATH= ../$(BIN)/goldai-ingest-specs \
		tests/fixtures/specdump_estimated.json --equity $(EQUITY) --risk $(RISK)

clean:  ## Remove build artefacts and caches
	rm -rf $(VENV)
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	find . -type d -name '*.egg-info' -prune -exec rm -rf {} +
	rm -rf $(PKG)/.pytest_cache $(PKG)/.ruff_cache $(PKG)/.mypy_cache
