#!/bin/bash
# Build both the macOS .dmg and the Windows .exe launchers into dist/.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
"$HERE/build_macos.sh"
"$HERE/build_windows.sh"
