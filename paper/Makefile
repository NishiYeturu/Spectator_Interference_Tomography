# Paper builds. Every number comes from generated/numbers.tex (python -m experiments.make_tables).
#   make            anonymous TMLR submission  -> build/sit-tmlr.pdf
#   make preprint   named preprint (arXiv)     -> build/sit-preprint.pdf
#   make arxiv      flattened source bundle    -> build/sit-arxiv.tar.gz (compiles stand-alone)
#   make workshop   4-page workshop version    -> build/sit-workshop.pdf
#   make pages      where each built version's main text ends, against its length limit
LATEXMK ?= latexmk -pdf -interaction=nonstopmode -halt-on-error -file-line-error
BUILD := build

.PHONY: all tmlr preprint arxiv workshop pages clean
all: tmlr

$(BUILD):
	mkdir -p $(BUILD)

tmlr: | $(BUILD)
	rm -f tmlr/preprint.flag
	cd tmlr && $(LATEXMK) -jobname=main main.tex
	cp tmlr/main.pdf $(BUILD)/sit-tmlr.pdf

preprint: | $(BUILD)
	touch tmlr/preprint.flag
	cd tmlr && $(LATEXMK) -jobname=main-preprint main.tex; status=$$?; rm -f preprint.flag; exit $$status
	cp tmlr/main-preprint.pdf $(BUILD)/sit-preprint.pdf

arxiv: | $(BUILD)
	python3 make_bundle.py --out $(BUILD)/arxiv
	cd $(BUILD)/arxiv && $(LATEXMK) main.tex && cp main.pdf ../sit-arxiv-check.pdf
	cd $(BUILD)/arxiv && rm -f main.aux main.log main.out main.blg main.fls main.fdb_latexmk main.pdf
	tar -C $(BUILD)/arxiv -czf $(BUILD)/sit-arxiv.tar.gz .

workshop: | $(BUILD)
	cd workshop && $(LATEXMK) -jobname=main main.tex
	cp workshop/main.pdf $(BUILD)/sit-workshop.pdf

pages:
	python3 check_pages.py

clean:
	cd tmlr && latexmk -C -jobname=main main.tex; latexmk -C -jobname=main-preprint main.tex; true
	cd workshop 2>/dev/null && latexmk -C -jobname=main main.tex; true
	rm -rf $(BUILD)
