#!/usr/bin/env bash
# Build an anonymized copy of the repository for double-blind review (TMLR supplementary
# material), from the committed tree only.
#
#   scripts/release/anonymous_supplement.sh [out.zip]     # default: paper/build/sit-v2-supplement.zip
#
# It drops files that exist for the authors or name them (citation metadata, career and release
# notes, the v0.1 and workshop author blocks, compiled PDFs), replaces the authors' names, emails,
# GitHub handle and repository name in what remains, and fails if any identifying string is left.
# Raw production traces are never in the repository; large testbed and result files are kept so
# that reviewers can rerun the analyses. Check the archive by hand before uploading it.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
OUT=${1:-paper/build/sit-v2-supplement.zip}
mkdir -p "$(dirname "$OUT")"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
git archive --format=tar HEAD | tar -x -C "$TMP"

# Files written for the authors, or that identify them, are not part of the supplement. The
# verification logs (docs/logs) record the authors' machine and its paths; docs/TEST_REPORT.md
# summarizes them, and scripts/verify_all.py regenerates them.
for p in CITATION.cff .zenodo.json CODE_OF_CONDUCT.md docs/CAREER.md docs/PORTFOLIO.md \
         docs/ENDORSER_NOTE.md docs/FINAL_REPORT.md docs/RELEASE_CHECKLIST.md docs/DECISIONS.md \
         docs/VENUE.md docs/GITHUB_CONTRIBUTIONS.md docs/CONTRIBUTION_RECORD.md docs/SIGNOFF.md \
         docs/TMLR_READINESS.md docs/FINAL_PASS.md \
         docs/templates docs/logs paper/pdf paper/tmlr paper/workshop \
         paper/sections/acknowledgments.tex paper/v2/sections/acknowledgments.tex scripts/release; do
  rm -rf "${TMP:?}/$p"
done

# Replace identifying strings in every remaining text file.
grep -rlIZ -i -e 'ayaan' -e 'yeturu' -e 'sreenishanth' -e 'askhan21' -e 'nyeturu2' \
  -e 'ayaan-kk' -e 'SIT-2' -e 'Arizona State' -e 'Grainger' -e 'Urbana-Champaign' "$TMP" \
  | xargs -0 -r sed -i \
      -e 's#https://github\.com/ayaan-kk/SIT-2#[anonymized repository]#g' \
      -e 's#ayaan-kk/SIT-2#[anonymized repository]#g' \
      -e 's#@ayaan-kk#[anonymized]#g; s#ayaan-kk#[anonymized]#g' \
      -e 's#askhan21@asu\.edu#[anonymized email]#g; s#nyeturu2@illinois\.edu#[anonymized email]#g' \
      -e 's#Sreenishanth Yeturu#Anonymous Author#g; s#Yeturu, Sreenishanth#Anonymous Author#g' \
      -e 's#Ayaan Khan#Anonymous Author#g; s#Khan, Ayaan#Anonymous Author#g' \
      -e 's#The Grainger College of Engineering, University of Illinois Urbana-Champaign#[anonymized affiliation]#g' \
      -e 's#The Grainger College of Engineering#[anonymized affiliation]#g' \
      -e 's#University of Illinois Urbana-Champaign#[anonymized affiliation]#g' \
      -e 's#Arizona State University#[anonymized affiliation]#g' \
      -e 's#SIT-2#SIT#g'

# Nothing identifying may remain.
if grep -rnI -i -e 'ayaan' -e 'yeturu' -e 'sreenishanth' -e 'askhan21' -e 'nyeturu2' \
     -e 'Arizona State' -e 'Grainger' -e 'Urbana' "$TMP"; then
  echo "identifying strings remain; not writing $OUT" >&2
  exit 1
fi
rm -f "$OUT"
(cd "$TMP" && zip -qr -X - .) > "$OUT"
echo "wrote $OUT ($(du -h "$OUT" | cut -f1)); check it by hand before uploading"
