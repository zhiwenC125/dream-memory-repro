#!/usr/bin/env bash
# Create or update the GitHub Release asset for the packed plugin.
# Intended for GitHub Actions on main (GH_TOKEN / GITHUB_TOKEN with contents: write).
set -euo pipefail
asset=${1:?usage: publish-plugin-release.sh <dsh-dream-memory-*.tgz>}
tag=dsh-dream-memory-v0.1.0
title='dsh-dream-memory 0.1.0'
sha=${GITHUB_SHA:-unknown}
notes=$(mktemp)
cat >"$notes" <<EOF
DeepSeek Harness 插件安装包（纯 JavaScript，安装时不用允许构建脚本）。

本资产由提交 \`${sha}\` 的流水线打出来。同一个地址会在后续推送到 main 并通过检查后被新包覆盖，版本号仍是 0.1.0。

安装（把 \`headless\` 换成你实际使用的 profile）：

\`\`\`bash
dsh plugin --profile headless add https://github.com/zhiwenC125/dream-memory-repro/releases/download/dsh-dream-memory-v0.1.0/dsh-dream-memory-0.1.0.tgz
\`\`\`

装好后确认有插件层：

\`\`\`bash
dsh --profile headless --dump-config
\`\`\`

输出里应有 \`# == dsh-dream-memory\`。

也可以克隆仓库后从目录安装：

\`\`\`bash
git clone https://github.com/zhiwenC125/dream-memory-repro.git
cd dream-memory-repro
dsh plugin --profile headless add ./plugins/dsh-dream-memory
\`\`\`

说明见仓库 \`plugins/dsh-dream-memory/README.md\`。需要 python3 >= 3.10（sqlite3 带 FTS5）。本包在 \`@deepseek-ai/dsh\` 0.3.0-rc.3 上装过；这个 dsh 版本要求 Node.js 24.22.3 或更高的 24.x，或者 Node.js 26.13.1 或更高。
EOF

if gh release view "$tag" >/dev/null 2>&1; then
  gh release upload "$tag" "$asset" --clobber
  gh release edit "$tag" --title "$title" --notes-file "$notes"
else
  gh release create "$tag" "$asset" \
    --title "$title" \
    --notes-file "$notes" \
    --target "${GITHUB_SHA:?GITHUB_SHA is required to create the release}"
fi
rm -f "$notes"
echo "release asset updated: $tag"
