#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Reference solution applier for edtech_queue_recover_harbor_16996.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="${HARBOR_WORKSPACE:-/workspace}"
PATCH_FILE="${HARBOR_PATCH_FILE:-${SCRIPT_DIR}/reference.patch}"

if [[ ! -d "${WORKSPACE}/environment" ]]; then
  echo "ERROR: ${WORKSPACE}/environment not found" >&2
  exit 1
fi

if [[ ! -f "${PATCH_FILE}" ]]; then
  echo "ERROR: patch file not found: ${PATCH_FILE}" >&2
  exit 1
fi

cd "${WORKSPACE}"
patch -p1 --forward --batch < "${PATCH_FILE}"
echo "Applied $(basename "${PATCH_FILE}") cleanly to ${WORKSPACE}/environment"
