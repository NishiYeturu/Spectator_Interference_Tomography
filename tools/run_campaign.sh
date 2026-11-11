#!/usr/bin/env bash
# Run the Kinetix campaign level by level, for at most MINUTES, then exit cleanly.
# Re-run the same command to continue; finished runs and finished levels are skipped.
#   tools/run_campaign.sh test 110
#   REGIMES=d2 tools/run_campaign.sh test 110    (secondary study; marker DONE_d2)
set -u
PHASE=${1:?phase: dev or test}; MINUTES=${2:-110}
LEVELS=${LEVELS:-"grasp_easy catapult cartpole_thrust hard_lunar_lander mjc_half_cheetah mjc_swimmer"}
: "${RECKON_RTC_DIR:?}" "${RECKON_RTC_POLICIES:?}"
export JAX_PLATFORMS=cpu
PY=${PYTHON:-python}
REGIMES=${REGIMES:-d1,burst}
MARK=$([ "$REGIMES" = "d1,burst" ] && echo DONE || echo "DONE_${REGIMES//,/_}")
for L in $LEVELS; do
  [ -f "results/kinetix/$PHASE/$L/$MARK" ] && continue
  LEFT=$(( MINUTES - SECONDS / 60 ))
  [ "$LEFT" -le 3 ] && break
  "$PY" -u experiments/kinetix/campaign.py --level "$L" --phase "$PHASE" --max-minutes "$LEFT" --regimes "$REGIMES" 2>&1 \
    | grep --line-buffered -v -i "warn" >> "results/kinetix/$PHASE/campaign.log"
done
ls results/kinetix/"$PHASE"/*/"$MARK" 2>/dev/null | wc -l | xargs echo "levels finished ($REGIMES):"
