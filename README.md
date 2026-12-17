# Dream memory 复现（Claude Agent Memory + Dreaming）

> **这是什么：** 在上一轮最小复现之上补齐的**全量工程复现**，可在本地离线运行。目标是把 Anthropic Engineering 文章 [*The components of agent memory*](https://www.anthropic.com/research/components-of-agent-memory)（Lance Martin，2026-11-06）里讲的 **四层 agent 记忆** 和 **离线 Dreaming（做梦式整理）** 做成能跑起来的工程。它**不是** Claude Dreaming 的逐行完整复现，也**不是** Claude Code 的源码。
> **这份 README 依据：** 本目录下的实际代码（`dream_memory/`、`demo/`、`tests/`、`pyproject.toml`）、`FULL-REPRO.md`、`IMPLEMENTATION.md`，以及拆解材料 `/workspace/claude-memory/Claude-Agent-Memory-拆解与架构复现方案.md`、`/workspace/claude-memory/article-breakdown.md`。
> **版本状态：** 本文按 2026-12-17 12:40 前后（北京时间）的全量复现代码写成。代码之后如果有改动，以代码为准。

**关于名字：** 任务里叫它“Claude Code 的 Dream memory”。原文中 “dreaming” 指的是 Claude 的 agent 记忆在空闲时离线整理记忆的过程；原文提到 Claude Code 的，是它的 auto memory 只把 `MEMORY.md` 的前 200 行或 25 KB 加载进每次会话，这一条在本项目里用作**顶层注入的容量上限**。本项目复现的是文章描述的记忆机制，并且是在上一轮最小复现上补齐的全量工程复现。它**不是** Claude Dreaming 的逐行完整复现，**不是** Claude Code 的源码，也不依赖 Claude Code。

**DeepSeek Harness 插件：** 可以装进 DeepSeek Harness 的插件在 [plugins/dsh-dream-memory/README.md](plugins/dsh-dream-memory/README.md)。推送到 `main` 并通过检查后，安装包在 [Release `dsh-dream-memory-v0.1.0`](https://github.com/zhiwenC125/dream-memory-repro/releases/tag/dsh-dream-memory-v0.1.0)。

**接到别的 harness：** 同一份记忆程序还可以从 OpenCode、Antigravity CLI（命令是 `agy`）、Claude Code、Codex、Pi，以及任何能接 MCP 或命令行的工具里用。安装和每个工具的命令在 [十一、接到各种 harness](#十一接到各种-harness)。这不是给每个工具各写一份记忆引擎。

---

## 目录

- [一、这个复现做什么](#一这个复现做什么)
- [二、怎么区分“原文说法”“复现建议”和“已实现”](#二怎么区分原文说法复现建议和已实现)
- [三、四层记忆](#三四层记忆)
- [四、Dreaming 怎么跑](#四dreaming-怎么跑)
- [五、安装](#五安装)
- [六、运行](#六运行)
- [七、目录说明](#七目录说明)
- [八、边界与未完全对齐 Claude 的部分](#八边界与未完全对齐-claude-的部分)
- [九、待核对清单](#九待核对清单)
- [十、参考材料](#十参考材料)
- [十一、接到各种 harness](#十一接到各种-harness)

---

## 一、这个复现做什么

用大白话说：Agent 每次开新会话都会“失忆”，除非之前把有用的东西存下来。存记忆有两个时机：

- **会话中在线写**：Agent 干活时，把当时觉得重要的观察写成**记忆笔记**。好处是马上能用；坏处是会分心，而且是按“当下”的判断写的，可能一开始就写错，或者后来情况变了笔记就过时了。
- **空闲时离线整理（Dreaming）**：在会话之间回头看原始记录（transcript），纠正错的笔记、把笔记整理成更好查的形式（比如 wiki）、决定哪些内容值得在下次会话开始时直接放进上下文。

上一轮先做了一个最小复现：四层存储、在线会话，以及一次离线 Dreaming。这一轮在那个基础上补成全量工程复现，加上了 D4 指令演化、并发写治理、回滚、调度、命令行和 TF-IDF 索引等。补齐的是工程能力，不是把 Claude 的 Dreaming 逐行搬过来。

这个项目用 Python 标准库实现了：

1. **四层记忆的存储**：transcript 日志、记忆笔记、wiki 页面、每次会话预加载的 `MEMORY.md`。
2. **在线会话接口**：会话开始时加载 `MEMORY.md`（按预算裁剪，预算可读 `meta/budgets.json`），会话中记录事件、起草和提交笔记、跨层搜索。
3. **一次离线 Dreaming**：先做快照，然后依次纠错、补缺口、建/更新 wiki、再补缺口、把已验证的笔记提升到 `MEMORY.md`，最后写审计记录。有评测失败信号时还会跑 D4。
4. **全量工程补齐**：D4 目标导向的指令演化、多 Agent 并发写治理、快照回滚、idle / scheduled / event 调度、命令行入口，以及本地 TF-IDF 索引。细节和边界见 `FULL-REPRO.md` 与第八节。
5. **端到端 demo**：`demo/run_demo.py` 模拟原文 Pokémon 里 Mt. Moon 的纠错例子。上一次会话写了一条方位写反的笔记；Dreaming 对照 transcript 把它改对；下一次会话读到的就是改对之后的记忆。另有 `demo/run_d4_demo.py` 演示 D4。

**重要限制：** 原文里 Dreaming 的判断是 Claude 模型做的。本项目为了不用 API key、不联网，把需要“判断”的步骤（判断笔记是否和 transcript 矛盾、怎么把笔记分组写成 wiki、断链该改指向哪个页面）换成了 `dream_memory/dreaming/standin.py` 里的**确定性规则**。所以它演示的是**流程和数据怎么流动**，不代表模型级的纠错或整理质量，也不复现原文里的任何基准分数。

---

## 二、怎么区分“原文说法”“复现建议”和“已实现”

本文用三种标记：

| 标记 | 意思 |
|---|---|
| **【原文】** | Anthropic 文章里明确说过的内容 |
| **【复现建议】** | 拆解/架构方案里为了落地提出的设计（目录布局、笔记状态、触发时机、并发规则等），**不是原文规定的** |
| **【已实现】** | 本目录当前代码里确实有的东西 |

还有 **【待核对】**：现在不确定、或者可能随代码变动，需要之后再确认的内容。

---

## 三、四层记忆

**【原文】** 文章 Figure 1 画了一个位于“上一次会话”和“下一次会话”之间、自底向上的记忆层级，共四层：

| 层 | 名称 | 大白话解释 | 什么时候进上下文 |
|---|---|---|---|
| L0 | Transcripts（会话记录） | 可搜索的事件日志，记下会话里发生了什么 | 需要时才搜索 |
| L1 | Memory notes（记忆笔记） | Claude 写下的显著观察、规则、计划 | 需要时才读取或搜索 |
| L2 | Memory representations（记忆表示，例如 wiki） | 一组互相链接的主题页面，像一张地图，帮 Agent 在越来越多的记忆里找到东西 | 需要时才读取或搜索 |
| L3 | Injected context（注入上下文） | 每次会话开始时，由 agent harness 预先放进上下文的一小份内容 | **每次会话都加载** |

**【原文】** Dreaming 可以从底层的 transcripts 向上作用于每一层；相邻的上层之间也可以双向整理。原文认为，把 transcript 搜索当作 Claude 记忆的基础是合理的。

**【原文】** 顶层必须保持小，原因有三：注入的内容占 token；一条错误笔记会被带进每一次会话；加载了也不保证照做（Claude Code 文档提示，指令文件越长，遵循度越低）。Claude Code 的 auto memory 只加载 `MEMORY.md` 的**前 200 行或 25 KB**，这部分开头相当于一个索引。

### 当前实现里的四层

**【已实现】** 所有记忆都存在一个 `memory-root/` 目录里（demo 用的是 `demo/memory-root/`）：

| 层 | 代码 | 磁盘位置 | 说明 |
|---|---|---|---|
| L0 | `dream_memory/transcripts.py` | `transcripts/sessions/{session_id}.jsonl`、`transcripts/index/sessions.sqlite` | 事件一行一条追加写入，每条带 sha256 哈希；用 SQLite FTS5 做全文搜索，搜索语法出错时退回 `LIKE` 匹配 |
| L1 | `dream_memory/notes.py` | `notes/_staging/`（草稿）、`notes/by-date/YYYY/MM/{note_id}.md`（已提交） | 笔记是带 YAML 风格 frontmatter 的 Markdown，正文分 `## Claim`、`## Evidence`、`## Rule / Plan` |
| L2 | `dream_memory/wiki.py` | `wiki/pages/{slug}.md`、`wiki/index.md`、`wiki/_graph/links.json`、`wiki/_graph/broken-links.json` | 页面之间用 `[[slug]]` 链接；写入页面时自动刷新链接图和断链清单 |
| L3 | `dream_memory/injected.py`、`dream_memory/budget.py` | `MEMORY.md` | 会话开始时按 200 行 / 25 KB 裁剪（按整行累加，不切断 UTF-8 字符） |

**指针格式**【已实现】：笔记通过“指针”指向证据或其他层的内容：

- `transcript:{session_id}#{event_id}`
- `notes:{note_id}`
- `wiki:pages/{slug}`

### 笔记的状态

**【复现建议】** 架构方案建议给笔记加状态：`hypothesis → tested → verified`，另外有 `conflict`、`deprecated`；只有 `verified` 的条目才能提升到 L3；标记为 `verified` 必须有来源指针。这些是方案设计，原文没有给出笔记 schema。

**【已实现】** 代码里有这五种状态。起草或提交一条 `verified` 笔记时，如果没有来源指针，会直接报错。提升到 `MEMORY.md` 时，只考虑状态为 `verified` 且带来源的笔记。“hypothesis → tested → verified” 在代码里是允许的状态值，但代码里**没有**强制只能按这个顺序流转。

### 在线会话怎么用记忆

**【已实现】** `dream_memory/session.py` 里的 `Session` 对应 agent harness 在一次会话里会用到的几个动作：

1. `Session.start(...)`：建好目录，按预算加载 `MEMORY.md`，并往 transcript 里记一条 `session_start`。
2. `log(...)`：往本会话的 transcript 追加一条事件。
3. `note_draft(...)`：把笔记草稿写进 `notes/_staging/`。如果没传来源，默认用来源为“本会话最近一条事件”。
4. `note_commit(...)`：把草稿从 `_staging` 移到 `notes/by-date/年/月/`。
5. `search(query, layers=...)`：在 transcripts、notes、wiki 里搜索（默认三层都搜）。
6. `close()`：记一条 `session_closed`。

**注意：** “什么值得记”（显著性判断）在代码里没有自动完成，demo 是直接调用 `note_draft` 写笔记的。

---

## 四、Dreaming 怎么跑

### 原文里的五种作用

**【原文】** Dreaming 有五种作用。架构方案把它们编号为 D1–D5：

| 编号 | 作用 | 原文里的例子 |
|---|---|---|
| D1 | 纠正记忆 | Pokémon Mt. Moon：笔记把 PokéCenter 的方位写错了，Dreaming 对照 transcript 发现并改写 |
| D2 | 构建新的记忆表示（如 wiki） | Stainless 文档语料上增量构建 wiki；wiki 和搜索一起用效果最好 |
| D3 | 把笔记提升到记忆层级顶部 | 提升到每次会话都加载的注入层；同时把细节下沉、留下链接，保持顶层小 |
| D4 | 让记忆围绕特定目标 | LAB 收购任务：反思失败 → 修改 wiki 构建指令 → 重建 wiki |
| D5 | 补上单个会话留下的缺口 | 第二轮 Dreaming 把指向不存在页面 `escrow-agreement` 的链接改到已有的 `buyer-form-escrow-agreement`，并新增索引等页面 |

### 当前实现的一次 Dreaming

**【已实现】** 入口是 `dream_memory/dreaming/pipeline.py` 里的 `run_dreaming(memory_root, goals=[...])`。顺序按架构方案建议的阶段编排（方案里的阶段顺序本身是【复现建议】）：

```text
A  快照：把 MEMORY.md、notes/、wiki/、meta/ 复制到 dreaming/snapshots/{run_id}/
B  D1 纠错：逐条检查已提交的笔记，对照它来源所在会话的 transcript；判断矛盾就改写主张，
         在 Evidence 里记下纠正原因和原来的主张，并提高 promote_score
C  D5 补缺口（第一遍）：把指向不存在页面的链接改到已有页面，不新建页面
D  D2 建/更新 wiki：按笔记的第一个标签分组，每组生成一个 wiki 页面（跳过 deprecated / conflict 笔记）
E  D5 补缺口（第二遍）：再修一次断链。无法确认是同一文档的断链保持未解决，不新建没有来源的占位页
F  D3 提升：用已验证且带来源的笔记重建 MEMORY.md，wiki 页面列进 Memory Index；超出预算的笔记
         不写正文，只在 Memory Index 里留一行 “(demoted) … → notes:…”
G  写审计：dreaming/audits/{run_id}.json 和 {run_id}.diff.md
   （有评测失败信号时跑 D4；否则审计注明 skipped。指令在 meta/wiki_build_instructions.md，D2 会读取。）
```

几点说明：

- **判断步骤用的是替身**【已实现】：
  - D1 会读 transcript 事件的普通 `text`，也会读 `ground_truth` / `fact` / `correct_claim`。笔记没有来源指针时，会在已有 transcript 里查找依据。判定仍限于“笔记和依据提到同样的对象、但方向相反”（east/west、north/south、left/right、above/below），所以**不是通用的事实核查**。
  - D5 的断链修复只靠一张已确认的别名表（如 `escrow-agreement → buyer-form-escrow-agreement`、`mt-moon-entrance → mt-moon`）。不再用 slug 包含关系改指向。无法确认是同一文档时保持断链，也不新建没有来源的占位页。
- **D2 改为增量维护**：再次运行 dreaming 时，只更新页面里 `<!-- dream:claims -->` 管理的主张区，页面其余正文（包括手工改动）会保留。重复页只在已确认别名关系时合并。说法会对照来源做检查，冲突时加上标记。这仍是规则替身，不是模型逐页编辑。
- **快照与回滚**【已实现】：每次 dreaming 先快照；`rollback_from_snapshot` / `memory-dream rollback` 可恢复，并在回滚前写入 `pre_rollback_*` 快照以便撤销。
- **调度**【已实现】：DreamScheduler 支持 idle / scheduled / event；任务状态写入 dreaming/queue/{pending,running,done,failed}/；同一 memory-root 默认单飞（含直接 run_dreaming）。具体间隔数值仍可按部署配置。

---

## 五、安装

**【已实现 / 本机核对过】**

- **依赖**：运行时只用 Python 3 标准库，另需标准库 `sqlite3` 带 FTS5。不需要 API key，不联网。`pyproject.toml` 的运行依赖为空。
- **最低版本**：`pyproject.toml` 声明 `requires-python >=3.10`。换环境时请确认 FTS5 可用。本机核对环境是 Python 3.13.5。
- **命令行 `memory-dream`**：这个命令由 `pyproject.toml` 的 `[project.scripts]` 注册，入口是 `dream_memory.cli:main`。要把它装进环境，可以在项目根目录执行 `pip install -e .`（这一步会用到 setuptools）。不安装也可以直接用 `python3 -m dream_memory`，效果相同。当前环境的 PATH 里没有 `memory-dream`，所以下面的命令行示例用模块方式写。
- **获取代码**：仓库在 https://github.com/zhiwenC125/dream-memory-repro 。克隆后在仓库根目录运行下面的命令。插件的安装方式见 [plugins/dsh-dream-memory/README.md](plugins/dsh-dream-memory/README.md)。

---

## 六、运行

以下命令都在项目根目录 `/workspace/dream-memory/` 下执行。

### 1. 跑端到端 demo

```bash
python3 demo/run_demo.py
```

demo 会做这些事：

1. **清空并重建** `demo/memory-root/`（注意：会删掉上一次 demo 的输出）。
2. 会话 A（`ses_demo_a`）：写入 transcript，其中一条记录了正确方位 “Mt. Moon entrance is east of the PokéCenter”；然后提交一条**故意写反**的笔记 “Mt. Moon entrance is west of the PokéCenter”，再提交一条已验证的计划笔记；最后预先放一个 wiki 页面 `mt-moon`。
3. 运行一次 Dreaming：D1 把写反的笔记改成 east，D2 生成 wiki 页面 `navigation`，D5 把 `navigation` 里指向不存在页面的 `[[mt-moon-entrance]]` 改成 `[[mt-moon]]`，D3 把两条已验证笔记写进 `MEMORY.md`。
4. 会话 B（`ses_demo_b`）：开始时加载 `MEMORY.md`，再搜索 “Mt. Moon”。
5. 成功时最后打印 `DEMO OK`。

### 2. 跑测试

```bash
python3 -m unittest discover -s tests -v
```

测试用的是标准库 `unittest`。当前 `tests/` 里有 13 个测试文件。除了原来的预算、会话、Dreaming、命令行，还有一套检查 MCP 服务、安装器和各 harness 适配文件。

### 3. 命令行入口

**【已实现】** 两个入口走同一套命令：

```bash
python3 -m dream_memory --help
python3 -m dream_memory.cli --help
memory-dream --help
```

`python3 -m dream_memory` 会调用 `dream_memory.cli`。`memory-dream` 是安装后的命令名；没安装时用前面两种模块方式即可。

子命令：

```bash
python3 -m dream_memory dream --root PATH
python3 -m dream_memory rollback --root PATH --list
python3 -m dream_memory rollback --root PATH --snapshot ID
python3 -m dream_memory prune --root PATH
python3 -m dream_memory schedule idle|scheduled|event --root PATH
python3 -m dream_memory d4 --root PATH [--apply] [--rebuild]
python3 -m dream_memory index --root PATH
python3 -m dream_memory search --query 文本
python3 -m dream_memory mcp
python3 -m dream_memory install opencode
```

`search`、`read`、`note`、`log`、`injected`、`mcp`、`install` 是给各种 harness 用的同一套入口，说明在 [十一、接到各种 harness](#十一接到各种-harness)。`--root` 可以不写，默认用 `DREAM_MEMORY_ROOT`，再没有就用 `~/.dream-memory`。

- `dream`：跑一次离线 Dreaming。
- `rollback`：列出快照，或按快照恢复。
- `prune`：归档或删除过期 wiki 页。
- `schedule`：按 idle、scheduled 或 event 触发。
- `d4`：根据评测失败做目标导向的指令演化。
- `index`：重建本地 TF-IDF 索引。这不是神经 embedding。

### 4. 在自己的代码里调用

Python API 示例：

```python
from dream_memory.session import Session
from dream_memory.dreaming import run_dreaming

s = Session.start("my-memory-root", "ses_001")   # 开始会话，加载 MEMORY.md
print(s.injected_load.text)
evt = s.log(actor="user", type="message", content={"text": "..."})
note = s.note_draft(title="...", claim="...", sources=[evt.pointer()])
s.note_commit(note.id)
s.close()

report = run_dreaming("my-memory-root", goals=["..."])  # 离线 Dreaming
```

### 本机运行结果

全量复现之后又加上了 harness 这一层。当前这次在本机跑 `python3 -m unittest discover -s tests` 的结果是 **67/67 通过**。`python3 demo/run_demo.py` 打印 `DEMO OK`，`python3 demo/run_d4_demo.py` 打印 `D4 DEMO OK`。

代码再改之后，提交前应重新运行测试。

---

## 七、目录说明

### 项目目录（当前实际存在）

```text
dream-memory/
├── README.md                      # 本说明文档
├── FULL-REPRO.md                  # 全量复现的改动、命令和边界
├── IMPLEMENTATION.md              # 较早的实现说明
├── pyproject.toml                 # 打包配置；注册命令 memory-dream；requires-python >=3.10
├── .github/workflows/ci.yml       # 测试、demo、插件打包；main 上发布安装包
├── plugins/dsh-dream-memory/      # DeepSeek Harness 插件（内置一份 dream_memory 拷贝）
├── scripts/                       # 同步插件内的 dream_memory、检查安装包、发布 Release
├── dream_memory/                  # 核心代码包
│   ├── __init__.py
│   ├── __main__.py                # python -m dream_memory
│   ├── cli.py                     # 命令行：dream / rollback / prune / schedule / d4 / index
│   ├── paths.py                   # memory-root 目录布局，初始化目录和默认文件
│   ├── budget.py                  # L3 预算：读取 meta/budgets.json，按 200 行 / 25 KB 裁剪
│   ├── frontmatter.py             # 简易 frontmatter 解析/写出（只用标准库）
│   ├── transcripts.py             # L0：JSONL 事件日志 + SQLite FTS5 索引
│   ├── notes.py                   # L1：笔记、状态、草稿 → 提交
│   ├── wiki.py                    # L2：wiki 页面、[[链接]] 图、断链、改指向
│   ├── injected.py                # L3：MEMORY.md 的加载和重建
│   ├── session.py                 # 在线会话接口
│   ├── vector_index.py            # 本地 TF-IDF 索引（不是神经 embedding）
│   └── dreaming/
│       ├── __init__.py
│       ├── pipeline.py            # Dreaming 编排：快照 → D1 → D5 → D2 → D5 → D3 → 审计，必要时 D4
│       ├── correct.py             # D1 纠错
│       ├── wiki_upsert.py         # D2 建/更新 wiki
│       ├── promote.py             # D3 提升到 MEMORY.md
│       ├── gap_fill.py            # D5 补缺口
│       ├── standin.py             # 代替模型判断的确定性规则
│       ├── adapters.py            # 离线规则判断，以及可选的 HTTP 模型判断
│       ├── goal_evolve.py         # D4 目标导向的指令演化
│       ├── failure_reflect.py     # D4 用的失败反思
│       ├── instructions.py        # wiki 构建指令的读取、保存和历史
│       ├── governance.py          # 并发写：文件锁、比较交换、提案队列
│       ├── prune.py               # wiki 清理
│       ├── rollback.py            # 从快照恢复
│       └── scheduler.py           # idle / scheduled / event 调度
├── demo/
│   ├── run_demo.py                # 端到端 demo
│   ├── run_d4_demo.py             # D4 demo
│   └── memory-root/               # demo 运行后生成的记忆目录（输出）
├── tests/                         # 13 个测试文件，当前共 67 个测试
└── adapters/                      # OpenCode、agy、Claude Code、Codex、Pi 的薄适配
```

### memory-root 记忆目录（demo 运行后的样子）

```text
demo/memory-root/
├── MEMORY.md                                  # L3 注入上下文
├── meta/
│   └── budgets.json                           # 预算配置（初始化时写入）
├── transcripts/                               # L0
│   ├── sessions/ses_demo_a.jsonl
│   ├── sessions/ses_demo_b.jsonl
│   └── index/sessions.sqlite                  # FTS5 全文索引
├── notes/                                     # L1
│   ├── _staging/                              # 草稿
│   └── by-date/2026/12/{note_id}.md           # 已提交的笔记
├── wiki/                                      # L2
│   ├── index.md
│   ├── pages/mt-moon.md
│   ├── pages/navigation.md
│   └── _graph/
│       ├── links.json
│       └── broken-links.json
└── dreaming/
    ├── queue/{pending,running,done,failed}/   # 调度任务状态；proposals/ 为并发写提案
    ├── snapshots/{run_id}/                    # 运行前的快照（MEMORY.md、notes、wiki、meta）
    └── audits/{run_id}.json、{run_id}.diff.md # 审计记录
```

补充说明：

- meta/budgets.json 会在初始化时写入；BudgetLimits.from_root / InjectedStore 会读取 injected.max_lines / max_bytes（缺省回退 200/25600）。
- 已有 `dreaming/locks/`、`meta/entity-ownership.json`、调度 queue；`notes/by-topic/`、`trash/`、`access-stats.jsonl` 等仍属可选。
- demo 输出里的笔记 ID 和 run ID 每次运行都会变。

---

## 八、边界与未完全对齐 Claude 的部分

上一轮缺口已在全量复现中补齐（详见 FULL-REPRO.md）。仍须如实说明的边界：

- 离线替身不是 Claude：默认 OfflineRuleJudge；设 DREAM_MEMORY_LLM_URL 才走 HTTP 模型。
- D4 再评估是启发式：不复现 Harvey LAB 41/57 或 57/57（原文数字，非本项目结果）。
- 向量索引：stdlib TF-IDF（meta/vector_index.json），不是神经 embedding；transcript 主路径仍是 SQLite FTS5。
- 并发治理：文件锁 + CAS + 提案队列。
- 断链只重定向确认别名；不做 compaction / 权重学习。
- 不是对 Claude Dreaming 的逐行完整复现。

已实现：D4（D2 读指令）、R1-R4、owners/write_mode 强制、通用方向纠错、重复页合并、prune、回滚、调度单飞、CLI/pyproject、budgets.json。



- **F5 孤立页边界**：无来源、无入链但带 claim 的孤立页不会自动归档（即使 require_sources_for_keep=True），因为无法可靠区分 Dreaming 生成页和人工页，自动归档可能误删人工页。可人工加 <!-- dream:stale --> 后再 prune。详见 FULL-REPRO.md 第九节。


- **替身边界：朝向措辞**：目前只识别 faces、facing、overlooks、fronts 等朝向动词，不覆盖 looks onto 这类说法。
- **替身边界：路线措辞**：只有命中已识别路线词的路线句才会被跳过。列表之外的说法，例如 Cross to ...、Use the ... entrance，仍可能被改写。
- **替身边界：主语位置**：主语判断依赖英文语序。主语不在系动词或朝向动词之前，或者主语里没有可识别的实体名时，可能漏纠。复核里观察到的例子包括句首的朝向动词（Facing Driftmere Strand on the south side is the ice house.）和代词主语（It faces the south side of Driftmere Strand.）。
- 以上几条是离线规则替身的边界，本轮不扩展为通用语义判断。

## 九、待核对清单

下面这些已经能按当前代码确定，不再列为待确认：

- 命令行入口已经有了：`memory-dream`，以及 `python3 -m dream_memory`、`python3 -m dream_memory.cli`。
- `pyproject.toml` 已经有了，并声明 `requires-python >=3.10`。
- `meta/budgets.json` 会被读取：`BudgetLimits.from_root` 读取其中的 `injected.max_lines` / `max_bytes`，缺省时回退到 200 行 / 25600 字节。
- 回滚、调度、D4、并发治理已经实现。边界见第八节与 `FULL-REPRO.md`。

仍待确认的只有：

1. `pyproject.toml` 写了许可证为 MIT，但目录里没有单独的许可证文件。仓库地址是 https://github.com/zhiwenC125/dream-memory-repro 。
2. 测试数量和 demo 输出会随代码变化。提交前应重新运行 `python3 -m unittest discover -s tests`。插件是否被模型真正调用，见插件 README，不要把“插件层已加载”说成“模型会用记忆”。

---

## 十、参考材料

- 原文：[*The components of agent memory*](https://www.anthropic.com/research/components-of-agent-memory)，本地副本 `/workspace/claude-memory/source-article.md`
- 中文拆解：`/workspace/claude-memory/article-breakdown.md`
- 架构复现方案：`/workspace/claude-memory/Claude-Agent-Memory-拆解与架构复现方案.md`
- 本项目全量复现说明：`FULL-REPRO.md`
- 本项目实现说明：`IMPLEMENTATION.md`

---

## 十一、接到各种 harness

记忆引擎只有一份，就是这个仓库里的 `dream_memory`。DeepSeek Harness 插件、命令行、MCP 服务，调用的都是 `dream_memory.ops` 里的同一套动作。不是给每个工具各写一个记忆程序。

DeepSeek 插件目录里仍然带一份 Python 拷贝，这样装插件时不用再 `pip install`。那份拷贝必须和仓库里的包一致，流水线会核对。

这不是 Claude Code 的源码。默认判断仍是离线规则。只有设置了 `DREAM_MEMORY_LLM_URL` 时，Python 侧才会改走 HTTP 判断。

下面这些 harness 都能接 **MCP 的 stdio 服务**。没有适配器的工具，只要能启动一个本地命令，或者能跑 shell，也可以用同一份。

服务命令：

```bash
python3 -m dream_memory.mcp_server
```

装好以后也可以用 `dream-memory-mcp`。记忆目录默认是 `~/.dream-memory`，可以用 `DREAM_MEMORY_ROOT` 改。

模型能看到的工具：

| 工具 | 做什么 |
|---|---|
| `memory_search` | 在会话记录、笔记、wiki 里搜索 |
| `memory_read` | 按指针读一条 |
| `memory_write_note` | 写一条长期笔记 |
| `memory_log` | 记一条对话。harness 自己不记会话时用 |
| `memory_injected` | 读按预算裁过的 `MEMORY.md` |
| `memory_dream` | 马上跑一次离线 Dreaming |
| `memory_rollback` | 列出快照，或按快照恢复 |

命令行是同一套动作，给没有 MCP 的 harness 用：

```bash
python3 -m dream_memory search --query 要找的话
python3 -m dream_memory read --pointer notes:note_xxx
python3 -m dream_memory note --title 标题 --claim 要记住的话
python3 -m dream_memory log --text 一段对话
python3 -m dream_memory injected
python3 -m dream_memory dream
python3 -m dream_memory rollback --list
```

### 先拿到这份代码

```bash
git clone https://github.com/zhiwenC125/dream-memory-repro.git
cd dream-memory-repro
pip install -e .
```

需要 Python 3.10 或更高，并且自带的 sqlite3 要有 FTS5。

只想要引擎和 MCP 服务、暂时不装某个工具的插件时，等 `main` 上的流水线通过后，可以装这个包：

```bash
pip install https://github.com/zhiwenC125/dream-memory-repro/releases/download/dream-memory-v0.3.0/dream_memory-0.3.0.tar.gz
```

这个 tar.gz 里没有 `adapters/`。Claude 和 agy 的插件目录在仓库里，也在该 Release 页面自动附上的 Source code 压缩包里。DeepSeek 插件的旧包还在 [Release `dsh-dream-memory-v0.1.0`](https://github.com/zhiwenC125/dream-memory-repro/releases/tag/dsh-dream-memory-v0.1.0)，没有删。

装到某个 harness：

```bash
python3 -m dream_memory.install_harness opencode
python3 -m dream_memory.install_harness agy
python3 -m dream_memory.install_harness claude
python3 -m dream_memory.install_harness codex
python3 -m dream_memory.install_harness pi
```

想先看它会写哪些文件、先不写盘：

```bash
python3 -m dream_memory.install_harness all --dry-run
```

安装器还会把一段技能说明拷到 `~/.agents/skills/dream-memory/SKILL.md`。那个文件带 `dream-memory-managed`。你改过、又没有这行标记的话，安装器不会覆盖。

### OpenCode

依据是 OpenCode 自己的文档：[MCP servers](https://opencode.ai/docs/mcp-servers/)。当前 V2 把服务器写在 `mcp.servers` 下面，本地服务的 `command` 是一个数组。安装命令：

```bash
curl -fsSL https://opencode.ai/v2/install | bash
# 或者
npm install -g @opencode/cli
```

然后在本仓库里：

```bash
python3 -m dream_memory.install_harness opencode
```

它写入 `~/.config/opencode/opencode.json`，并把 `codemode` 设为 false，让模型直接看到 `memory_search` 这些工具，而不是只在代码模式里调用。文件里如果已经有注释，安装器不覆盖原文件，改在旁边写 `opencode.dream-memory.json`。

官方命令也能加服务器：

```bash
opencode mcp add --global dream-memory -- python3 -m dream_memory.mcp_server
```

这条不一定会写上记忆目录。要用安装器，或者自己在 `environment` 里加上 `DREAM_MEMORY_ROOT`。

### agy（Google Antigravity CLI）

这里的 agy 就是 Google Antigravity 的命令行，命令名是 `agy`。依据是它自己的文档：[CLI commands](https://antigravity.google/docs/cli/reference/)、[MCP](https://antigravity.google/docs/mcp/)、[Plugins](https://antigravity.google/docs/plugins/)。安装：

```bash
curl -fsSL https://antigravity.google/cli/install.sh | bash
```

本仓库的适配是一个本地插件 `adapters/agy`：`plugin.json`、`mcp_config.json`、会话开始时注入 `MEMORY.md` 的 hook、一条规则和一项技能。

```bash
python3 -m dream_memory.install_harness agy
```

这会把插件链接到 `~/.gemini/config/plugins/dream-memory`。官方安装命令是：

```bash
agy plugin install ./adapters/agy
```

`agy plugin install` 会把插件拷进那个目录。两种不要叠着装两遍，否则可能出现两套工具。插件会在新会话开始时把裁剪过的 `MEMORY.md` 放进上下文。

只登记 MCP、不要这段注入时：

```bash
agy mcp add -e DREAM_MEMORY_ROOT=$HOME/.dream-memory dream-memory -- python3 -m dream_memory.mcp_server
```

### Claude Code

依据是 Claude Code 文档里的 [MCP](https://code.claude.com/docs/en/mcp) 和插件布局。带 `.claude-plugin/plugin.json` 的技能目录会在会话里加载。

```bash
python3 -m dream_memory.install_harness claude
```

这会把 `adapters/claude` 链接到 `~/.claude/skills/dream-memory`。里面有 MCP 服务，也有 SessionStart 钩子，会话开始时把裁剪过的 `MEMORY.md` 放进上下文。

也可以只用 MCP，不装这个插件：

```bash
claude mcp add --scope user --transport stdio dream-memory -e DREAM_MEMORY_ROOT=$HOME/.dream-memory -- python3 -m dream_memory.mcp_server
```

这个版本的 Claude Code 里，环境变量要写在服务器名字后面，用 `-e`。装了上面的插件就不必再执行这条。

### Codex

依据是 Codex 的 MCP 说明：[Model Context Protocol](https://learn.chatgpt.com/docs/extend/mcp)。配置在 `~/.codex/config.toml` 的 `[mcp_servers.dream-memory]`。

```bash
python3 -m dream_memory.install_harness codex
```

官方命令：

```bash
codex mcp add dream-memory -- python3 -m dream_memory.mcp_server
```

安装器还会写上记忆目录。你自己已经写过同名的表、又没有安装器的标记时，安装器不会改那个文件。

### Pi

Pi 是 [pi.dev](https://docs.pi.dev/latest/quickstart) 上的编码代理。这次按它自己的安装说明，npm 包是 `@earendil-works/pi-coding-agent`，命令是 `pi`。MCP 写在 `~/.pi/agent/mcp.json`，依据是 [MCP Servers](https://docs.pi.dev/latest/mcp)。

```bash
npm install -g --ignore-scripts @earendil-works/pi-coding-agent
python3 -m dream_memory.install_harness pi
```

官方命令：

```bash
pi mcp add dream-memory -- python3 -m dream_memory.mcp_server
```

`pi mcp add` 默认把工具放进 codemode。安装器写的配置把 `exposure` 设成 `direct`，模型会直接看到这些记忆工具。

### 没有适配器的 harness

任何能启动本地进程的 MCP 客户端，都用这个形状（把 `python3` 换成你机器上的解释器）：

```bash
python3 -m dream_memory.install_harness any
```

它会把一段 JSON 打出来，对应文件在 `adapters/any/mcp.json`。

只有 shell、没有 MCP 时，用上面的 `python3 -m dream_memory ...`。这种 harness 不会自动调用记忆，需要你在它的说明文件里写清楚什么时候运行这些命令。

### DeepSeek Harness

原来的插件还在，安装方式没变，见 [plugins/dsh-dream-memory/README.md](plugins/dsh-dream-memory/README.md)。它的默认记忆目录仍是 `~/.dsh/dream-memory`，不会因为这次改动跑到 `~/.dream-memory`。想和别的 harness 共用一份记忆：

```bash
DREAM_MEMORY_ROOT=~/.dream-memory
```

写在该插件的环境或 `memoryRoot` 配置里。

### 这次实际跑过什么

没有看到任何一个真实模型调用这些记忆工具。下面只说明工具本身有没有装上、有没有连上 MCP。不要把“连上了”理解成“模型会用记忆”。

| 工具 | 这次的情况 |
|---|---|
| 本仓库测试 | `python3 -m unittest discover -s tests`：67 通过。两个 demo 分别打印 `DEMO OK`、`D4 DEMO OK`。插件目录 `npm test`：2 通过。 |
| OpenCode 2.5.1（`@opencode/cli`） | 按它自己的 `opencode mcp add` 写出的配置形状，和安装器一致。服务日志里有 `mcp connected server=dream-memory tools=7`。同一次 `opencode mcp list` 仍打印 `No MCP servers configured`。没有跑模型。 |
| Pi 1.10.0（`@earendil-works/pi-coding-agent`） | `pi mcp list --json` 里 `dream-memory` 的状态是 `connected`，工具名是上面那 7 个。没有跑模型。 |
| Claude Code 2.1.351 | `claude plugin validate ./adapters/claude` 通过。`claude --plugin-dir ./adapters/claude mcp list` 显示 `plugin:dream-memory:dream-memory` 为 Connected。用户级 `claude mcp add` 之后，`claude mcp list` 也显示 Connected。没有登录，没有跑模型。 |
| Codex CLI 0.178.0 | `codex mcp list` 能看到 `dream-memory`，状态是 enabled。`codex exec` 停在 `Not logged in`。没有看到 Codex 真正拉起这个服务，也没有跑模型。 |
| agy 1.5.32 | `agy plugin validate ./adapters/agy` 通过，只提示没有 logo。`agy plugin install ./adapters/agy` 装上了技能、规则、MCP 和 hook。接着 `agy --print` 要求登录 Google，日志里有一次重载插件 MCP 的记录，然后认证失败。没有看到连接成功，也没有跑模型。 |
| DeepSeek Harness | 这台机器的 Node 是 22.24，达不到文档里的 dsh 0.3.0-rc.3 对 Node 24.22.3 的要求，所以没有再跑 `dsh plugin add`。插件自己的测试通过了。GitHub Actions 里的插件任务仍会在 Node 24.24 上安装 dsh 并检查。 |

Pi 1.10 用换行分隔的 JSON 跟 MCP 说话，Claude Code 用的是带 `Content-Length` 的帧。这个服务两种都认。

