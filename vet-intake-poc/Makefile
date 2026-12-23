# make data | pipeline | report | test | all     (design doc §4)
PY := $(shell test -x .venv/bin/python && echo .venv/bin/python || echo python)
export PYTHONPATH := src

.PHONY: all maps data pipeline report results h4 train test clean

all: clean data pipeline report results h4 train test

maps:        ## regenerate breeds.csv, complaint_groups.csv and config/local_maps/* from dialects.py
	$(PY) -m intake.dialects

data:        ## synthetic payloads + ground truth
	$(PY) -m intake.generate

pipeline:    ## ingest -> map -> validate -> standardise -> snapshot
	$(PY) -m intake.adapter
	$(PY) -m intake.mapping
	$(PY) -m intake.validate
	$(PY) -m intake.standardise
	$(PY) -m intake.snapshot

report:      ## quality.json, Figure 2, Tables 2 and 3, E5 experiments
	$(PY) -m intake.report

h4:          ## exploratory E9 placement analysis outputs into h4/ (needs `make report`)
	$(PY) -m intake.e9

train:       ## Section 3 PoC: two clean retrains, reference change, release-gate demo, registry guard -> s3/ (needs `make report`)
	$(PY) -m train.run_all

test:
	$(PY) -m pytest -q

clean:
	rm -rf h4 s3 data figures/fig1_pipeline.* figures/fig2_completeness.* tables/*.tex

results:     ## collect figures, tables, quality.json and LaTeX snippets into results/ for Overleaf
	$(PY) -m intake.results
