#!/usr/bin/env bash
# Final sequence on a freshly created VM, part A (before the reboot). Every step is recorded as produced.
set -u
cd /home/securec || exit 2
E=/home/securec/evidence-final
S=/home/securec/src/scripts/sandbox
R="${S}/record-evidence.sh"
mkdir -p "${E}"
: > "${E}/phase-a-status.txt"
note() { echo "$1: exit $2" >> "${E}/phase-a-status.txt"; }

sudo bash "${R}" "${E}/01-setup-plan.log" bash "${S}/setup-worker-host.sh" --plan > /dev/null 2>&1; note "01 setup --plan (fresh machine)" $?
sudo bash "${R}" "${E}/02-setup-first-run.log" bash "${S}/setup-worker-host.sh" --yes > /dev/null 2>&1; note "02 setup --yes (first run)" $?
sudo bash "${R}" "${E}/03-setup-second-run.log" bash "${S}/setup-worker-host.sh" --yes > /dev/null 2>&1; note "03 setup --yes (second run)" $?

# Undo one thing the setup did, as an upgrade might, and see that it is noticed and repaired.
sudo systemctl enable --now apport.service > /dev/null 2>&1
bash "${R}" "${E}/04-host-state-with-apport-switched-back-on.log" bash "${S}/check-host-state.sh" > /dev/null 2>&1; note "04 host state with apport switched back on (must be 1)" $?
sudo bash "${R}" "${E}/05-setup-repair-run.log" bash "${S}/setup-worker-host.sh" --yes > /dev/null 2>&1; note "05 setup --yes (repair)" $?

bash "${R}" "${E}/06-host-state-before-reboot.log" bash "${S}/check-host-state.sh" > /dev/null 2>&1; note "06 host state before reboot" $?
bash "${R}" "${E}/07-validation-before-reboot.log" bash "${S}/run-sandbox-validation.sh" > /dev/null 2>&1; note "07 validation before reboot" $?
bash "${R}" "${E}/08-fail-closed-before-reboot.log" bash "${S}/check-fail-closed.sh" > /dev/null 2>&1; note "08 fail-closed before reboot" $?

sudo chown -R securec:securec "${E}"
echo "PHASE-A-DONE" >> "${E}/phase-a-status.txt"
