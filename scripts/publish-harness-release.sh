#!/usr/bin/env bash
# Create or update the GitHub Release for the harness-neutral Python package.
# Does not delete or replace the DeepSeek plugin release dsh-dream-memory-v0.1.0.
set -euo pipefail
asset=${1:?usage: publish-harness-release.sh <sdist.tar.gz>}
version=$(python3 -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])")
tag="dream-memory-v${version}"
title="dream-memory ${version}"
base=$(basename "$asset")
sha=${GITHUB_SHA:-unknown}
notes=$(mktemp)
cat >"$notes" <<EOF
同一份 Dream memory，给 OpenCode、Antigravity（\`agy\`）、Claude Code、Codex、Pi，以及任何能接 MCP 或命令行的 harness 用。DeepSeek Harness 插件仍在另一个 Release：[\`dsh-dream-memory-v0.1.0\`](https://github.com/zhiwenC125/dream-memory-repro/releases/tag/dsh-dream-memory-v0.1.0)。本发布不删除那个包。

这个文件由提交 \`${sha}\` 的流水线打出来。它是 Python 源码包，里面是记忆引擎、命令行和 MCP 服务。各 harness 的薄适配在本 tag 的 Source code 压缩包里（GitHub 自动附上），路径是 \`adapters/\`。

只装引擎和 MCP 服务：

\`\`\`bash
pip install https://github.com/zhiwenC125/dream-memory-repro/releases/download/${tag}/${base}
python3 -m dream_memory.mcp_server
\`\`\`

要连上具体的 harness，请克隆仓库后安装：

\`\`\`bash
git clone https://github.com/zhiwenC125/dream-memory-repro.git
cd dream-memory-repro
pip install -e .
python3 -m dream_memory.install_harness opencode
python3 -m dream_memory.install_harness agy
python3 -m dream_memory.install_harness claude
python3 -m dream_memory.install_harness codex
python3 -m dream_memory.install_harness pi
\`\`\`

用法见仓库 \`README.md\` 的「接到各种 harness」。需要 python3 >= 3.10，并且 sqlite3 带 FTS5。这不是 Claude Code 的源码。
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
echo "release asset updated: $tag ($base)"
