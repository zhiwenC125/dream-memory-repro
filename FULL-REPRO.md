# Dream memory 全量复现说明（FULL-REPRO）

**作者**：Amberlie  
**时间**：2026-12-17（Asia/Shanghai）  
**基线**：本地快照 /workspace/dream-memory-mvp-8472c4e/（对应 GitHub 提交 8472c4e）；本目录在其上继续实现。  
**约束**：未推送 GitHub；未联系用户；未写 Obsidian；未改动 mvp 快照目录。

依据：source-article.md、02-amberlie-architecture-repro.md、README 第八节 / IMPLEMENTATION.md、full-repro-checklist.md。

---

## 一、改动清单（对照需求 1–9 / 清单 F1–F9）

### 1 / F1 — D4 目标导向的指令演化

- 可替换指令：meta/wiki_build_instructions.md（dreaming/instructions.py）
- D2 实际读取：run_wiki_upsert → load_policy → draft_wiki_from_notes(mode=...)
- 组织随指令变：Mode shared_summary 按话题合并；Mode per_entity 每实体一页
- 演化循环：eval_failures.jsonl → reflect → 门控提案 → save_instructions（含历史）→ 可选 rebuild → reevaluate → d4_audit_*.json
- 指令历史可回退：meta/wiki_build_instructions_history/{stamp}_before.md + rollback_instructions
- 不宣称本项目跑出 41/57 或 57/57（原文数字）

验证：test_01；demo/run_d4_demo.py（before contract 一页 → after 三实体页）。

### 2 / F2 — 多 Agent 并发写 R1–R4

- R1 entity-ownership.json
- R2 WikiStore.upsert(writer=) 拒绝非 owner；Governance 提案队列
- R3 verbatim_spans 校验
- R4 页锁 + base_hash CAS；冲突不静默覆盖

验证：test_02（含 WikiWriteDenied）。

### 3 / F3 — 纠错去领域硬编码

- _entity_overlap 内容词交集；correct 兜底只用笔记自身 token
- OfflineRuleJudge 默认 / HttpLLMJudge 可插拔；文档标明离线规则不是 Claude 判断

验证：test_03 library/Main Street；P1/P3 回归。

### 4 / F4 — 重复页发现与合并

- 确认别名、显式 alias、相同规范化标题、高 Jaccard 且同标题
- 禁止仅凭 slug 包含合并（contract 与 contract-a 不合并）
- claims 区外正文保留，不依赖 MANUAL

验证：test_04；test_p5c。

### 5 / F5 — Wiki prune

- 归档 stale 页；剔除 deprecated/conflict claims；审计 JSON
- 不按 MANUAL 等标记词决定是否保留手工正文

验证：test_05。

### 6 / F6 — 快照回滚

- rollback_from_snapshot 真恢复 MEMORY.md/notes/wiki/meta
- CLI：memory-dream rollback

验证：test_06。

### 7 / F7 — 调度

- idle / scheduled / event 真正调用 run_dreaming
- dreaming.lock 单飞

验证：test_07。

### 8 / F8 — CLI 与打包；budgets.json

- python -m dream_memory.cli；pyproject.toml entry memory-dream
- BudgetLimits.from_root 读取 meta/budgets.json

验证：test_08。

### 9 / F9 — 向量索引

- 已实现 stdlib TF-IDF（vector_index.py → meta/vector_index.json）
- 边界：不是神经 embedding；原文未要求向量；transcript 主路径仍为 SQLite FTS5
- 不做 compaction / 权重学习

验证：test_09。

---

## 二、命令与测试结果

    cd /workspace/dream-memory
    python3 -m unittest discover -s tests
    # Ran 33 tests (历史：第一轮 26，第二轮 31)
    # OK

    python3 demo/run_demo.py
    # DEMO OK

    python3 demo/run_d4_demo.py
    # before mode shared_summary pages ['contract']
    # after mode per_entity pages ['alpha-co', 'gamma-co', 'beta-co']
    # D4 DEMO OK

上一轮 17 个回归全部保留并通过；新增 test_full_repro 覆盖 1–9。

---

## 三、清单要点如何自检

| 清单点 | 验证方式 |
|---|---|
| F1 不是只写 Active Goals | D2 instruction_mode 随 Mode 变；demo 页集合变化 |
| F1 有指令历史 | save_instructions 写 _before.md |
| F2 owners 真正生效 | WikiWriteDenied |
| F3 不是加 library 进词表 | 无地点词表；通用内容词重叠 |
| F4 不只扩 alias 表 | 同标题合并；contract/contract-a 不合并 |
| F4/F5 不靠 MANUAL | _append_outside_claims；prune 无 MANUAL |
| F6 真恢复 | 污染后 rollback |
| F7 真跑 dreaming | scheduler 调 run_fn；忙时 skipped |
| F9 有实现或写清边界 | TF-IDF 已实现并写明非 embedding |

---

## 四、仍做不到的边界

1. 离线替身不等于 Claude（方向对立启发式，非通用 NLI）。
2. 默认无真实 LLM（除非 DREAM_MEMORY_LLM_URL）。
3. D4 再评估是启发式，不是 Harvey LAB brief 分；41/57、57/57 仅属原文。
4. TF-IDF 非 embedding；同义改写召回弱。
5. 文件锁级并发，非分布式强一致。
6. 不做 compaction、权重学习。
7. 断链只重定向确认别名，不建无来源 stub。

---

## 五、主要路径

dream_memory/dreaming/{adapters,instructions,goal_evolve,governance,prune,rollback,scheduler}.py
dream_memory/dreaming/{standin,correct,wiki_upsert,pipeline}.py
dream_memory/{wiki,budget,vector_index,cli,__main__}.py
pyproject.toml, tests/test_full_repro.py, demo/run_d4_demo.py, FULL-REPRO.md

包版本 0.2.0。

---

## 七、清单复核后的补丁（2026-12-17 第二轮）

针对独立核对中仍失败的项：

1. **并发**：页锁改为 O_CREAT|O_EXCL 原子创建；过期租约仅在 token 未变时回收；锁内始终 CAS（即使调用方省略 base_hash）；冲突入提案。新增 test_10 六进程追加。
2. **owners**：省略 writer= 不再冒充 owner；需显式 writer；dreaming 传入 dream:wiki_upsert。test_02 覆盖 omit。
3. **D4**：failure_reflect 支持转述失败与 per_person / by_timeline / per_entity；不再因单独出现 contract 词跳到 LAB 预设。test_11。
4. **调度**：queue 状态机 + 原子 dreaming.lock；run_dreaming(acquire_lock=True) 默认单飞。test_12。
5. **回滚**：恢复前写入 pre_rollback_* 并可在审计中找到。test_13。
6. **README**：去除与实现矛盾的「无回滚/无调度/D4 未跑/无锁」表述。
7. **同来源重复页**：same_sources 合并；保留双方 claims 外正文。test_14。
8. **prune**：无来源 orphan 归档仍为 opt-in（require_sources_for_keep），避免误删手工页；文档已说明；不依赖 MANUAL。

### 本轮测试

    python3 -m unittest discover -s tests
    # Ran 31 tests ... OK

    python3 demo/run_demo.py   # DEMO OK
    python3 demo/run_d4_demo.py  # D4 DEMO OK

---

## 八、第三轮修复：共享 notes 指针的 claim 丢失

问题：重复页合并时 _merge_claim_lines 以 notes: 指针为键，两条不同 claim 若引用同一 notes:n9，后一条会覆盖前一条（harbor-lease 的 rent 12 丢失，只剩 deposit 3）。

修复：_merge_claim_lines 新增 by_text 参数。
- 重复页合并（_merge_one）使用 by_text=True：按规范化后的整行文本去重，不同 claim 文本都保留，相同 claim 行不会重复。
- D2 增量更新仍按 notes: 指针为键，已纠正的笔记会替换同一页上它之前的 claim 行，避免旧错误 claim 残留。
- claims 区外手工正文（含不含 MANUAL 的文字）继续保留；contract 与 contract-a 仍不合并。

回归测试：tests/test_shared_pointer_merge.py
- test_distinct_claims_same_pointer_both_survive：rent 12 与 deposit 3 都在；两边手工文字都在；第二次合并后各出现一次。
- test_similar_slugs_different_entities_not_merged：contract 与 contract-a 不合并。

### 最新结果

    python3 -m unittest discover -s tests
    Ran 33 tests in ~4.3s
    OK

    python3 demo/run_demo.py      # DEMO OK
    python3 demo/run_d4_demo.py   # D4 DEMO OK


---

## 九、第四轮修复（按 full-repro-review.md）

1. **去掉 demo 硬编码链接**：standin.draft_wiki_from_notes 原来在 slug 为 navigation 时强制加入 See also [[mt-moon-entrance]]，已删除。Related 链接现在只来自笔记 claim 中作者自己写的 [[...]]，没有固定目标。
2. **纠错不误伤计划笔记**：standin 新增 classify_statement，区分计划/路线句与地点陈述句。
   - 笔记 kind 为 plan，或没有系动词但含路线/祈使用词（reach、go、through、via 等）的笔记，判为计划/路线，不做方向纠错，不会被改写成地点描述。
   - 只把地点陈述笔记与 transcript 中的地点陈述句比较；transcript 按句切分，Mt.、St. 等缩写不会被切开，纠正结果只取矛盾的那一句。
   - 普通 transcript 文本纠错和无来源笔记的 transcript 检索保持不变；没有加入 pharmacy、Oak Avenue 等词。
3. **F5 孤立页边界（选择写明边界，不做自动归档）**：
   - 无来源、无入链、但带 claim 的孤立页不会被归档，即使 require_sources_for_keep=True（该选项只归档由 Dreaming 生成、claims 区为空的无来源页）。
   - 原因：页面本身无法可靠区分「Dreaming 生成」和「人工编写」。例如人工页也可以带 claims 区和无来源的正文；按生成痕迹判断可能误删人工页。按 MANUAL 之类标记词判断又被清单禁止。
   - 需要清理这类页面时，由人工在页面加 <!-- dream:stale --> 后再运行 prune，或人工处理。

回归测试：tests/test_review_round4.py（7 个）。数据不用 demo 名称：navigation 与 navigation-ferry 主题页不含 mt-moon-entrance；笔记中自带的 [[trailhead-board]] 会被保留；pharmacy / Oak Avenue 计划笔记保持不变；路线句即使 kind 为 fact 也不改；pharmacy / Oak Avenue 地点矛盾在有来源和无来源时都能纠正。

### 最新结果

    python3 -m unittest discover -s tests
    Ran 40 tests
    OK

    python3 demo/run_demo.py      # DEMO OK；Corrected note claim: Mt. Moon entrance is east of the PokéCenter
    python3 demo/run_d4_demo.py   # D4 DEMO OK


---

## 十、第五轮修复：faces 等朝向动词的地点陈述

问题：上一轮加入的 classify_statement 只把含 is/are/lies/sits/stands/located 等系动词的句子当作地点陈述，所以 faces 句被判为 other，不会纠错。例如 The atelier faces the south side of Cobalt Quay. 对上 north 时，有来源和无来源都不纠正。

修复：
- _LOCATION_PATTERNS 增加朝向动词 faces / face / facing / overlooks / overlook / fronts。
- classify_statement 原来只检查 _LOCATION_PATTERNS[0]；改为检查全部地点模式。
- faces 不在路线词表中，不会被判为计划。计划/路线句仍跳过纠错。没有加入地名。

回归测试：tests/test_orientation_faces.py（5 个），使用未出现过的名称：atelier / Cobalt Quay、museum entrance / Cedar Lane、observatory / Juniper Rise。覆盖 faces 分类、有来源和无来源的 faces 矛盾，以及计划笔记不变、pharmacy / Oak Avenue 有来源和无来源仍能纠正。

### 最新结果

    python3 -m unittest discover -s tests
    Ran 45 tests
    OK

    python3 demo/run_demo.py      # DEMO OK
    python3 demo/run_d4_demo.py   # D4 DEMO OK


### 第五轮后续修复：side / of 误判为地点陈述

问题：上一轮把 classify_statement 改成检查全部 _LOCATION_PATTERNS，其中包含 side|of，于是含 side 或 of 的路线句被判为 location 并被改写。
- 修复前：Go through the west side of Lantern Wharf to reach the boathouse. 被改写为 The boathouse is on the east side of Lantern Wharf.
- 修复前：Head past the south side of Rowan Gate toward the chapel.（无来源）被改写为 The chapel is on the north side of Rowan Gate.

修复：
- 删除 side|of 模式。地点陈述只由系动词（is/are/lies/sits/stands/located 等）或朝向动词（faces/facing/overlooks/fronts 等）判定。
- 有系动词或朝向动词时判为 location，即使句中也有路线词，朝向句不会被路线词抢走。
- 两者都没有、但有路线词时判为 plan；kind 为 plan 时一律跳过。faces 不会被判为 plan。没有加入地名。

修复后：
- 上面两条路线句分别判为 plan，有来源和无来源都保持不变。
- atelier / Cobalt Quay 与 museum entrance / Cedar Lane 的 faces 矛盾，有来源和无来源都仍能纠正。
- Reach the pharmacy by going through Oak Avenue from the west. 仍保持不变。

回归测试：tests/test_route_side_of.py（8 个），使用 Lantern Wharf / Rowan Gate / Tidal Causeway / Mariner Point 等未用过的名称，覆盖含 side of 的路线句有来源和无来源保持不变、kind 为 plan 一律跳过、朝向句含路线词仍为 location、faces 用例，以及原有计划和系动词用例。

    python3 -m unittest discover -s tests
    Ran 53 tests
    OK

    python3 demo/run_demo.py      # DEMO OK
    python3 demo/run_d4_demo.py   # D4 DEMO OK

---

## 十一、第六轮修复：共享动词被当成共享实体

问题：同实体判断只要求 _entity_overlap >= 1，而 faces、sits、stands 不在停用词中。两个不同地点的句子只要共用动词，就被当成同一实体。
例如 transcript The observatory faces the north side of Heron Slip. 会把笔记 The tannery faces the south side of Sable Yard. 改写成 observatory 那句，有来源和无来源都如此；sits、stands 的不同地点笔记也会被这样改写。

修复：把通用的地点/朝向动词（lies、sits、stands、located、faces、facing、overlooks、fronts 等）加入停用词 _STOP，使它们不计入实体重合。只按地点名或实体名的实质重合判断。没有加入任何地名。

回归测试：tests/test_entity_overlap_verbs.py（3 个测试方法，含子用例）。覆盖：
- 不同地点的 faces、sits、stands，有来源和无来源都不改写；
- 同一地点的 is、sits、stands、faces 矛盾，有来源和无来源都纠正；
- 含 side of 的路线句、计划句、本来正确的笔记都不改写。

### 替身边界

- **替身边界：朝向措辞**：目前只识别 faces、facing、overlooks、fronts 等朝向动词，不覆盖 looks onto 这类说法。
- **替身边界：路线措辞**：只有命中已识别路线词的路线句才会被跳过。列表之外的说法，例如 Cross to ...、Use the ... entrance，仍可能被改写。
- 以上两条是离线规则替身的边界，本轮不扩展为通用语义判断。

### 最新结果

    python3 -m unittest discover -s tests
    Ran 56 tests
    OK

    python3 demo/run_demo.py      # DEMO OK
    python3 demo/run_d4_demo.py   # D4 DEMO OK

### 第六轮后续修复：按主语判断是否同一实体

问题：上一轮只把地点/朝向动词排除出实体重合，不同地点只要共用 end、closed、restored、entrance 等非实体词，仍会被改写。
- 修复前：The salt store faces the east end of Amber Lane. 对上 The ferry office faces the west end of Alder Quay. 被改写（共用 end），有来源和无来源都如此。
- 修复前：salt store / ferry office 共用 closed 或 restored 的句子也被改写。
- 修复前：The library entrance faces the west side of River Road. 对上 museum entrance 被改写（共用 entrance）；tannery 对上同一 Oak Avenue 上的 pharmacy 也被改写。

修复：新增 _subject_tokens，取第一个系动词或朝向动词之前的内容词作为主语，并去掉 entrance、end、corner 等泛指部位的通用词（按通用词排除，不是按地名）。_entity_overlap 改为只比较两边主语的重合。没有加入地名。

修复后（均检查有来源和无来源）：
- 上述不同地点用例全部保持不变，包括共用 end、closed、restored、entrance 的情况，以及 tannery / observatory、sits、stands。
- 同一地点仍能纠正：The lighthouse, facing the west end of Umber Docks, has been restored. 改为 east；demo 的 Mt. Moon entrance is west of the PokéCenter 改为 east；pharmacy is、granary sits、windmill stands、atelier faces、salt store end、museum entrance faces 的矛盾也都能纠正。
- 含 side of 的路线句、计划句、本来正确的笔记保持不变。
- 已知限制：主语判断依赖英文语序（主语在系动词或朝向动词之前）；主语里只有泛指词而没有实体名的句子不会被纠正。

回归测试：tests/test_subject_overlap.py（3 个测试方法，含子用例），使用 salt store / Amber Lane、ferry office / Alder Quay、cooperage / chandlery、Umber Docks 等名称。

### 最新结果

    python3 -m unittest discover -s tests
    Ran 59 tests
    OK

    python3 demo/run_demo.py      # DEMO OK
    python3 demo/run_d4_demo.py   # D4 DEMO OK
