# Paper builds. Every number comes from generated/numbers.tex (python -m experiments.make_tables).
#   make            anonymous TMLR submission  -> build/sit-tmlr.pdf
#   make preprint   named preprint (arXiv)     -> build/sit-preprint.pdf
#   make arxiv      flattened source bundle    -> build/sit-arxiv.tar.gz (compiles stand-alone)
#   make workshop   4-page workshop version    -> build/sit-workshop.pdf
#   make pages      where each built version's main text ends, against its length limit
#   make v2         v0.2 anonymous TMLR submission -> build/sit-v2-tmlr.pdf
#   make v2-preprint v0.2 named preprint          -> build/sit-v2-preprint.pdf
#   make v2-arxiv   v0.2 flattened source bundle  -> build/sit-v2-arxiv.tar.gz (compiles stand-alone)
#   make v3         v0.3 anonymous TMLR build      -> build/sit-v3-tmlr.pdf (not submitted)
#   make v3-preprint v0.3 named preprint          -> build/sit-v3-preprint.pdf
LATEXMK ?= latexmk -pdf -interaction=nonstopmode -halt-on-error -file-line-error
BUILD := build

.PHONY: all tmlr preprint arxiv workshop pages clean v2 v2-preprint v2-arxiv v3 v3-preprint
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

v2: | $(BUILD)
	rm -f v2/preprint.flag
	cd v2 && $(LATEXMK) -jobname=main main.tex
	cp v2/main.pdf $(BUILD)/sit-v2-tmlr.pdf

v2-preprint: | $(BUILD)
	touch v2/preprint.flag
	cd v2 && $(LATEXMK) -jobname=main-preprint main.tex; status=$$?; rm -f preprint.flag; exit $$status
	cp v2/main-preprint.pdf $(BUILD)/sit-v2-preprint.pdf

v2-arxiv: | $(BUILD)
	python3 make_bundle.py --version v2 --out $(BUILD)/arxiv-v2
	cd $(BUILD)/arxiv-v2 && $(LATEXMK) main.tex && cp main.pdf ../sit-v2-arxiv-check.pdf
	cd $(BUILD)/arxiv-v2 && rm -f main.aux main.log main.out main.blg main.fls main.fdb_latexmk main.pdf
	tar -C $(BUILD)/arxiv-v2 -czf $(BUILD)/sit-v2-arxiv.tar.gz .

v3: | $(BUILD)
	rm -f v3/preprint.flag
	cd v3 && $(LATEXMK) -jobname=main main.tex
	cp v3/main.pdf $(BUILD)/sit-v3-tmlr.pdf

v3-preprint: | $(BUILD)
	touch v3/preprint.flag
	cd v3 && $(LATEXMK) -jobname=main-preprint main.tex; status=$$?; rm -f preprint.flag; exit $$status
	cp v3/main-preprint.pdf $(BUILD)/sit-v3-preprint.pdf

pages:
	python3 check_pages.py

clean:
	cd tmlr && latexmk -C -jobname=main main.tex; latexmk -C -jobname=main-preprint main.tex; true
	cd workshop 2>/dev/null && latexmk -C -jobname=main main.tex; true
	cd v2 2>/dev/null && latexmk -C -jobname=main main.tex; latexmk -C -jobname=main-preprint main.tex; true
	cd v3 2>/dev/null && latexmk -C -jobname=main main.tex; latexmk -C -jobname=main-preprint main.tex; true
	rm -rf $(BUILD)
