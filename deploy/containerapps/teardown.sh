#!/usr/bin/env bash
# Section 10.5: everything lives in one resource group; deleting it removes every resource, the same day.
# usage: bash deploy/containerapps/teardown.sh [--yes]
set -u
. "$(dirname "$0")/../common.sh"
run az group delete --name "${GROUP:-ledgergate-lab}" --yes
