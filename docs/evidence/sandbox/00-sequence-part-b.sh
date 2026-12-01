#!/usr/bin/env bash
# Final sequence, part B (after the reboot). The validation run here is the one kept as evidence.
set -u
cd /home/securec || exit 2
E=/home/securec/evidence-final
S=/home/securec/src/scripts/sandbox
W=/home/securec/src/services/execution-worker
R="${S}/record-evidence.sh"
PY=/opt/securec-worker/venv/bin/python
rm -f "${E}"/09-* "${E}"/1[0-8]-* "${E}/kernel-log-of-the-final-boot.txt"
: > "${E}/phase-b-status.txt"
note() { echo "$1: exit $2" >> "${E}/phase-b-status.txt"; }

bash "${R}" "${E}/09-host-state-after-reboot.log" bash "${S}/check-host-state.sh" > /dev/null 2>&1; note "09 host state after reboot" $?
bash "${R}" "${E}/10-validation-after-reboot.log" bash "${S}/run-sandbox-validation.sh" > /dev/null 2>&1; note "10 validation after reboot (the final complete run)" $?

# The same three things once more, each on its own, as raw output.
bash "${R}" "${E}/11-environment-check.log" env TERM=dumb isolate-check-environment > /dev/null 2>&1; note "11 isolate-check-environment (1 is expected: it also judges timing settings)" $?
cd "${W}" || exit 2
bash "${R}" "${E}/12-selftest.log" env -i PATH=/usr/local/bin:/usr/bin:/bin SECUREC_ENV=test SECUREC_SANDBOX=isolate SECUREC_FIRST_BOX_ID=890 "${PY}" -m worker.selftest > /dev/null 2>&1; note "12 python -m worker.selftest" $?
bash "${R}" "${E}/13-host-suite.log" env SECUREC_REQUIRE_ISOLATE_HOST=1 "${PY}" -m pytest -p no:cacheprovider -vv -rs tests/test_isolate_host.py > /dev/null 2>&1; note "13 host suite" $?
bash "${R}" "${E}/14-unit-tests-on-the-host.log" "${PY}" -m pytest -p no:cacheprovider -vv -rs tests/test_units.py tests/test_isolate_unit.py tests/test_fail_closed.py > /dev/null 2>&1; note "14 unit tests on the host" $?
cd /home/securec || exit 2
bash "${R}" "${E}/15-fail-closed-after-reboot.log" bash "${S}/check-fail-closed.sh" > /dev/null 2>&1; note "15 fail-closed after reboot" $?
bash "${R}" "${E}/16-host-state-at-the-end.log" bash "${S}/check-host-state.sh" > /dev/null 2>&1; note "16 host state at the end" $?
bash "${R}" "${E}/17-isolate-raw-reports.log" "${PY}" "${S}/show-isolate-reports.py" > /dev/null 2>&1; note "17 isolate's raw reports" $?
bash "${R}" "${E}/18-observations.log" bash /home/securec/observations.sh > /dev/null 2>&1; note "18 observations" $?
cp /home/securec/observations.sh "${E}/18-observations.sh"
sudo dmesg > "${E}/kernel-log-of-the-final-boot.txt" 2>/dev/null
echo "PHASE-B-DONE" >> "${E}/phase-b-status.txt"
