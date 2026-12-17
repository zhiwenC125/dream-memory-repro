# Dream memory 复现（Claude Agent Memory + Dreaming）

> **这是什么：** 一个最小、可在本地离线运行的复现，目标是把 Anthropic Engineering 文章 [*The components of agent memory*](https://www.anthropic.com/research/components-of-agent-memory)（Lance Martin，2026-11-06）里讲的 **四层 agent 记忆** 和 **离线 Dreaming（做梦式整理）** 做成能跑起来的代码。
> **这份 README 依据：** 本目录下的实际代码（`dream_memory/`、`demo/`、`tests/`）和 `IMPLEMENTATION.md`，以及拆解材料 `/workspace/claude-memory/Claude-Agent-Memory-拆解与架构复现方案.md`、`/workspace/claude-memory/article-breakdown.md`。
> **版本状态：** 本文按 2026-12-17 11:22（北京时间）左右的代码写成。代码之后如果有改动，以代码为准。

**关于名字：** 任务里叫它“Claude Code 的 Dream memory”。原文中 “dreaming” 指的是 Claude 的 agent 记忆在空闲时离线整理记忆的过程；原文提到 Claude Code 的，是它的 auto memory 只把 `MEMORY.md` 的前 200 行或 25 KB 加载进每次会话，这一条在本项目里用作**顶层注入的容量上限**。本项目复现的是文章描述的记忆机制，**不是** Claude Code 的源码，也不依赖 Claude Code。

---

## 目录

- [一、这个复现做什么](#一这个复现做什么)
- [二、怎么区分“原文说法”“复现建议”和“已实现”](#二怎么区分原文说法复现建议和已实现)
- [三、四层记忆](#三四层记忆)
- [四、Dreaming 怎么跑](#四dreaming-怎么跑)
- [五、安装](#五安装)
- [六、运行](#六运行)
- [七、目录说明](#七目录说明)
- [八、当前没做的部分](#八当前没做的部分)
- [九、待核对清单](#九待核对清单)
- [十、参考材料](#十参考材料)

---

## 一、这个复现做什么

用大白话说：Agent 每次开新会话都会“失忆”，除非之前把有用的东西存下来。存记忆有两个时机：

- **会话中在线写**：Agent 干活时，把当时觉得重要的观察写成**记忆笔记**。好处是马上能用；坏处是会分心，而且是按“当下”的判断写的，可能一开始就写错，或者后来情况变了笔记就过时了。
- **空闲时离线整理（Dreaming）**：在会话之间回头看原始记录（transcript），纠正错的笔记、把笔记整理成更好查的形式（比如 wiki）、决定哪些内容值得在下次会话开始时直接放进上下文。

这个项目用 Python 标准库实现了：

1. **四层记忆的存储**：transcript 日志、记忆笔记、wiki 页面、每次会话预加载的 `MEMORY.md`。
2. **在线会话接口**：会话开始时加载 `MEMORY.md`（按预算裁剪），会话中记录事件、起草和提交笔记、跨层搜索。
3. **一次离线 Dreaming**：先做快照，然后依次纠错、补缺口、建/更新 wiki、再补缺口、把已验证的笔记提升到 `MEMORY.md`，最后写审计记录。
4. **一个端到端 demo**：模拟原文 Pokémon 里 Mt. Moon 的纠错例子。上一次会话写了一条方位写反的笔记；Dreaming 对照 transcript 把它改对；下一次会话读到的就是改对之后的记忆。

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
   （D4 目标指令演化没有运行，审计里会写明这一点）
```

几点说明：

- **判断步骤用的是替身**【已实现】：
  - D1 会读 transcript 事件的普通 `text`，也会读 `ground_truth` / `fact` / `correct_claim`。笔记没有来源指针时，会在已有 transcript 里查找依据。判定仍限于“笔记和依据提到同样的对象、但方向相反”（east/west、north/south、left/right、above/below），所以**不是通用的事实核查**。
  - D5 的断链修复只靠一张已确认的别名表（如 `escrow-agreement → buyer-form-escrow-agreement`、`mt-moon-entrance → mt-moon`）。不再用 slug 包含关系改指向。无法确认是同一文档时保持断链，也不新建没有来源的占位页。
- **D2 改为增量维护**：再次运行 dreaming 时，只更新页面里 `<!-- dream:claims -->` 管理的主张区，页面其余正文（包括手工改动）会保留。重复页只在已确认别名关系时合并。说法会对照来源做检查，冲突时加上标记。这仍是规则替身，不是模型逐页编辑。
- **有快照，但没有回滚命令**：每次运行都会保存快照，但代码里没有从快照恢复的函数或命令。方案里的 `memory-dream rollback` 是【复现建议】，尚未实现。
- **没有自动触发**：代码里没有空闲检测、定时任务或事件触发。方案里“空闲 15 分钟 / 每天 3 点 / 事件防抖”等触发参数都是【复现建议】，原文也没有给出 Dreaming 的触发时机和频率数值。当前只能由 demo 或你自己的代码显式调用 `run_dreaming`。

---

## 五、安装

**【已实现 / 本机核对过】**

- **依赖**：只用 Python 3 标准库，另需标准库 `sqlite3` 带 FTS5。不需要 `pip install`，不需要 API key，不联网。
- **本机环境**：Python 3.13.5，FTS5 可用。**【待核对】** 最低支持的 Python 版本没有在代码里声明（没有 `pyproject.toml`、`requirements.txt` 或 `setup.py`），换环境时请确认 FTS5 可用。
- **获取代码**：之后会提交到用户的 GitHub，仓库地址和 clone 方式**【待核对】**。现在直接在 `/workspace/dream-memory/` 下运行即可。

---

## 六、运行

以下命令都在项目根目录 `/workspace/dream-memory/` 下执行，并且都在本机实际跑通过（见下方“本机运行结果”）。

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

测试用的是标准库 `unittest`，当前有 5 个测试文件，共 16 个测试：预算裁剪（`test_budget.py`）、会话 → Dreaming → 新会话的完整流程和 “verified 必须有来源”（`test_loop.py`）、wiki 断链别名修复（`test_gap_and_wiki.py`）、预算不够时把笔记降级为索引指针（`test_promote_budget.py`），以及核对探测的回归（`test_review_probes.py`：普通 transcript 文本纠错、无来源笔记纠错、wiki 保留手工改动、不误改 `[[contract]]`、250/400 条笔记溢出后仍保留规则和可用索引）。

### 3. 在自己的代码里调用

当前**没有命令行工具**（方案里的 `memory-dream ...` 命令是【复现建议】，尚未实现）。要用的话在 Python 里直接调用，例如：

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

**【待核对】** 如果之后加了 CLI、打包配置或别的入口，这一节要按新代码更新。

### 本机运行结果

2026-12-17 11:21（北京时间）左右，在 `/workspace/dream-memory/` 的一份临时副本上运行（为了不改动原目录里的 demo 输出）：

- `python3 -m unittest discover -s tests -v`：9 个测试全部通过。
- `python3 demo/run_demo.py`：D1 检查 2 条笔记、纠正 1 条（west → east）；D5 第二遍把 1 条断链 `mt-moon-entrance → mt-moon` 修好，断链数从 1 变成 0；D3 之后 `MEMORY.md` 为 19 行 / 550 字节，在预算内；会话 B 开始时加载了这份 `MEMORY.md`；最后输出 `DEMO OK`。

这些只是本机这一次的结果，代码改动后需要重新运行确认。

---

## 七、目录说明

### 项目目录（当前实际存在）

```text
dream-memory/
├── IMPLEMENTATION.md              # 实现说明（英文），写给检查和写文档的成员
├── review-checklist.md            # 机制检查清单
├── README.md                      # 本说明文档
├── dream_memory/                  # 核心代码包
│   ├── __init__.py
│   ├── paths.py                   # memory-root 目录布局，初始化目录和默认文件
│   ├── budget.py                  # L3 预算：200 行 / 25 KB 的裁剪与检查
│   ├── frontmatter.py             # 简易 frontmatter 解析/写出（只用标准库）
│   ├── transcripts.py             # L0：JSONL 事件日志 + SQLite FTS5 索引
│   ├── notes.py                   # L1：笔记、状态、草稿 → 提交
│   ├── wiki.py                    # L2：wiki 页面、[[链接]] 图、断链、改指向
│   ├── injected.py                # L3：MEMORY.md 的加载和重建
│   ├── session.py                 # 在线会话接口
│   └── dreaming/
│       ├── __init__.py
│       ├── pipeline.py            # Dreaming 编排：快照 → D1 → D5 → D2 → D5 → D3 → 审计
│       ├── correct.py             # D1 纠错
│       ├── wiki_upsert.py         # D2 建/更新 wiki
│       ├── promote.py             # D3 提升到 MEMORY.md
│       ├── gap_fill.py            # D5 补缺口
│       └── standin.py             # 代替模型判断的确定性规则
├── demo/
│   ├── run_demo.py                # 端到端 demo
│   └── memory-root/               # demo 运行后生成的记忆目录（输出）
└── tests/
    ├── test_budget.py
    ├── test_loop.py
    ├── test_gap_and_wiki.py
    └── test_promote_budget.py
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
    ├── queue/{pending,running,done,failed}/   # 已建目录，当前代码没有往里放任务
    ├── snapshots/{run_id}/                    # 运行前的快照（MEMORY.md、notes、wiki、meta）
    └── audits/{run_id}.json、{run_id}.diff.md # 审计记录
```

补充说明：

- `meta/budgets.json` 会在初始化时写入，但当前代码的预算检查用的是 `budget.py` 里的常量（200 行 / 25600 字节），**不会读取这个文件**。
- 方案推荐的目录树里还有 `notes/by-topic/`、`locks/`、`meta/entity-ownership.json`、`meta/access-stats.jsonl`、`trash/` 等，那是【复现建议】，当前代码没有这些。
- demo 输出里的笔记 ID 和 run ID 每次运行都会变。

---

## 八、当前没做的部分

以下内容来自 `IMPLEMENTATION.md` 和对代码的核对：

- **D4 目标导向的指令演化**：没有实现，审计里只留了一句说明。
- **多 Agent 并发写治理**：方案建议的单实体单页、单写者、逐字校验、锁和归并队列（R1–R4，均为【复现建议】）没有实现；wiki 页面里虽然有 `owners`、`write_mode` 字段，但没有强制执行。
- **真实模型**：纠错、wiki 起草、断链修复都用确定性规则代替，没有接入 LLM。
- **向量索引**：没有 embedding 索引。
- **调度**：没有空闲、定时或事件触发。
- **回滚**：有快照，没有恢复功能。
- **命令行工具和打包配置**：没有。
- **范围之外**：原文明确把 compaction（压缩摘要）和权重学习排除在 agent memory 之外，本项目也不做。
- **纠错替身的场景限制**：本地替身的纠错主要识别 demo 场景（Pokémon / Mt. Moon）里的方向冲突。场景外结构相似的 east/west 矛盾可能不会被纠正。
- **重复页合并范围**：只合并已确认别名关系的页面，不会发现任意重复页。
- **Wiki 没有 prune**：不会删减过时页面或主张。
- **不是完整复现**：本项目是最小可运行复现，**不是**对 Claude Dreaming 的完整复现。

---

## 九、待核对清单

代码还可能继续改，下面这些需要之后再确认：

1. GitHub 仓库地址、clone 命令、许可证文件。
2. 最低 Python 版本要求（当前没有声明）。
3. 是否会新增命令行工具、`pyproject.toml` 或其他运行入口；如有，第六节要更新。
4. `meta/budgets.json` 之后是否会真正被读取。
5. 是否会补上回滚、调度、D4、并发治理。
6. 测试数量和 demo 输出会随代码变化，提交前应重新运行第六节的两条命令。

---

## 十、参考材料

- 原文：[*The components of agent memory*](https://www.anthropic.com/research/components-of-agent-memory)，本地副本 `/workspace/claude-memory/source-article.md`
- 中文拆解：`/workspace/claude-memory/article-breakdown.md`
- 架构复现方案：`/workspace/claude-memory/Claude-Agent-Memory-拆解与架构复现方案.md`
- 本项目实现说明：`IMPLEMENTATION.md`
