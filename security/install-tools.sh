#!/usr/bin/env bash
set -euo pipefail
destination="$RUNNER_TEMP/security-tools"
mkdir -p "$destination"
cd "$destination"
curl --fail --location --retry 3 -o gitleaks.tar.gz https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz
echo '551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb  gitleaks.tar.gz' | sha256sum --check
tar -xzf gitleaks.tar.gz gitleaks
curl --fail --location --retry 3 -o codeql.tar.zst https://github.com/github/codeql-action/releases/download/codeql-bundle-v2.27.6/codeql-bundle-linux64.tar.zst
echo 'ebdb5704296af9751b378a03b24fe1f7ede5727455905bb64a9a82939beb1b4b  codeql.tar.zst' | sha256sum --check
tar --zstd -xf codeql.tar.zst
echo "$destination" >> "$GITHUB_PATH"
echo "$destination/codeql" >> "$GITHUB_PATH"
