#!/usr/bin/env bash
# Build and run the AP_IDS_Timing host unit tests (FW-01 IDST).
# Same strict flags as run_tests.sh; the header is C++11 and needs no ArduPilot tree.
# Usage: CXX=g++ ./run_timing_tests.sh [output-dir]
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="${1:-${TMPDIR:-/tmp}}"
cxx="${CXX:-g++}"
strict="-std=gnu++11 -O2 -Wall -Wextra -Werror -Wshadow -Wdouble-promotion -Wfloat-conversion -fno-exceptions -fno-rtti"
"$cxx" $strict -I "$here/../AP_IDS" "$here/test_idst_timing.cpp" -o "$out/test_idst_timing"
"$out/test_idst_timing"
