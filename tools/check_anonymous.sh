#!/usr/bin/env bash
# Check that the review PDF reveals no author identity (RA-L double-anonymous rules).
#   tools/check_anonymous.sh paper/track2_ieee/main.pdf
set -euo pipefail
pdf=${1:-paper/track2_ieee/main.pdf}
fail=0
meta=$(pdfinfo "$pdf")
text=$(pdftotext "$pdf" -)
for pat in "Ayaan" "Khan" "askhan" "Arizona State" "ASU" "ayaan-kk" "SIT-2" "github.com/ayaan"; do
  if grep -qiw -- "$pat" <<<"$meta"; then echo "FAIL: metadata contains '$pat'"; fail=1; fi
  if grep -qiw -- "$pat" <<<"$text"; then echo "FAIL: text contains '$pat'"; fail=1; fi
done
if grep -q "RESULT PENDING" <<<"$text"; then echo "FAIL: unresolved placeholder"; fail=1; fi
pages=$(pdfinfo "$pdf" | awk '/^Pages:/{print $2}')
echo "pages: $pages (RA-L base limit 6, references included)"
if [ "$pages" -gt 6 ]; then echo "FAIL: over 6 pages"; fail=1; fi
[ $fail -eq 0 ] && echo "PASS: anonymous, no placeholders, within 6 pages"
exit $fail
