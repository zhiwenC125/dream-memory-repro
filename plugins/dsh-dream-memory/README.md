# dsh-dream-memory

这是一个 DeepSeek Harness 插件。它把本仓库的 Python 记忆程序接到 harness 上：会话里的话会记下来，下次开始时把裁剪过的 `MEMORY.md` 放进系统提示词，并注册几个记忆工具。别的 harness 用的是同一套 `dream_memory.ops`，说明在仓库根目录 README 的「接到各种 harness」。这个插件目录里的 Python 仍是仓库的一份拷贝，流水线会核对两边一致。

插件是纯 JavaScript，没有构建步骤。Python 代码放在 `python/vendor/dream_memory/`，是仓库根目录 `dream_memory/` 的一份拷贝，所以装上插件不用再 `pip install`。两边不一致时，流水线会失败。改了根目录的 Python 代码后，在仓库根目录执行 `bash scripts/sync-plugin-vendor.sh` 再提交。

## 从 GitHub 拿到插件

需要已经能运行 `dsh`。本次检查用的是 `@deepseek-ai/dsh` 0.3.0-rc.3。这个版本的 dsh 要求 Node.js **24.22.3 或更高的 24.x**，或者 **26.13.1 或更高**。另外需要 **python3 >= 3.10**，并且自带的 sqlite3 要有 FTS5。

下面命令里的 `headless` 是 profile 名字。如果你的飞书机器人或其他入口用的是别的 profile，把名字换掉。装到一个 profile 不会影响另一个。

### 方式一：直接安装 GitHub Release 上的包

推送到 `main` 并且流水线通过之后，这个地址就是安装包（同一个地址以后会被新包覆盖，版本号仍是 0.1.0）：

https://github.com/zhiwenC125/dream-memory-repro/releases/download/dsh-dream-memory-v0.1.0/dsh-dream-memory-0.1.0.tgz

发布页：https://github.com/zhiwenC125/dream-memory-repro/releases/tag/dsh-dream-memory-v0.1.0

```bash
dsh plugin --profile headless add https://github.com/zhiwenC125/dream-memory-repro/releases/download/dsh-dream-memory-v0.1.0/dsh-dream-memory-0.1.0.tgz
```

也可以先把 `dsh-dream-memory-0.1.0.tgz` 下载到本机，再装本地文件：

```bash
dsh plugin --profile headless add ./dsh-dream-memory-0.1.0.tgz
```

这个 tgz 里包含本 README，不包含 `__pycache__`、`node_modules` 和本地测试。

### 方式二：克隆仓库，从插件目录安装

```bash
git clone https://github.com/zhiwenC125/dream-memory-repro.git
cd dream-memory-repro
dsh plugin --profile headless add ./plugins/dsh-dream-memory
```

### 方式三：从 Git 子目录安装，不用先克隆

子目录要写在链接里，并且整段要用引号包起来（里面有 `&`）：

```bash
dsh plugin --profile headless add 'git+https://github.com/zhiwenC125/dream-memory-repro.git#main&path:/plugins/dsh-dream-memory'
```

这三种都是纯 JavaScript 包，不跑 `prepare` 构建，所以不用在 profile 的 `pnpm-workspace.yaml` 里打开 `allowBuilds`。

### 确认装上了

```bash
dsh --profile headless --dump-config
```

输出里应有一行注释 `# == dsh-dream-memory`。对应 profile 目录里的 `package.json`，`dsh.profile.bundles` 里也应有 `dsh-dream-memory`。

`--dump-config` 只说明这一层配置已经接上，不会启动模型。

## 装上以后插件会做什么

记忆默认写在 `~/.dsh/dream-memory`。可以用环境变量 `DREAM_MEMORY_ROOT` 改地方。

代码里写好的行为是：

- 在系统提示词里加一段，名字是 `dream-memory:memory-md`。内容是按预算裁剪后的 `MEMORY.md`（大约最多 200 行或 25 KB）。记忆还是空的时候，这段可能只有默认标题。
- 监听 `session/event`，把用户消息、助手回复、工具调用和结果追加到 L0 transcripts。名字以 `memory_` 开头的工具调用不记，避免自己记自己。
- 向模型注册五个工具：`memory_search`（搜索）、`memory_read`（按指针读一条）、`memory_write_note`（写笔记）、`memory_dream`（马上跑一次 Dreaming）、`memory_rollback`（列出或恢复快照）。
- 进程还活着的时候，大约每 60 秒问一次调度器；记忆目录空闲超过 300 秒就跑 Dreaming。进程退出后，这个定时器也停了。如果 harness 每次任务结束就退出，空闲整理不会在退出之后继续跑。

Dreaming 的判断用的是仓库里的离线规则替身，不是 Claude，也不是 DeepSeek 模型。设了 `DREAM_MEMORY_LLM_URL` 时，Python 侧可以改走 HTTP 判断；插件默认不设置这个变量。

对话原文会写进记忆目录，每条大约最多 4000 字。

### 可以改的配置

写在该插件行的 config 里，或者用环境变量：

| 配置 | 环境变量 | 默认 |
|---|---|---|
| memoryRoot | `DREAM_MEMORY_ROOT` | `~/.dsh/dream-memory` |
| python | `DREAM_MEMORY_PYTHON` | `python3` |
| pythonPath | `DREAM_MEMORY_PY_PATH` | 空，用插件自带的 `python/vendor` |
| captureTranscripts | | 开 |
| injectMemory | | 开 |
| dreamOnIdle | | 开 |
| idleSeconds | | 300 |
| idleCheckSeconds | | 60 |

## 这次实际看过的，和还没看过的

检查环境：Node.js 24.24.0，`@deepseek-ai/dsh` 0.3.0-rc.3，Python 3.12，没有设置 `DEEPSEEK_API_KEY`。

已经看到的：

- 仓库根目录 `python3 -m unittest discover -s tests`：59 个测试通过。`python3 demo/run_demo.py` 打印 `DEMO OK`，`python3 demo/run_d4_demo.py` 打印 `D4 DEMO OK`。
- 插件目录 `npm test`（`node --test test/plugin.test.mjs`）：2 个通过。这次 Dreaming 报告里 `corrected` 是 0。测试写的那条方位笔记没有带 transcript 的 `ground_truth`，离线规则没有改它。
- `npm pack` 打出来的 `dsh-dream-memory-0.1.0.tgz` 里有 `README.md`，没有 `__pycache__`、没有 `node_modules`、没有 `test/`。用这条命令装进一个空的 `DSH_HOME` 后，`dsh --profile headless --dump-config` 里有 `# == dsh-dream-memory`：

  ```bash
  dsh plugin --profile headless add ./dsh-dream-memory-0.1.0.tgz
  ```

- 同一个空 profile 的做法，换成目录也行，dump 里同样有这一层：

  ```bash
  dsh plugin --profile headless add ./plugins/dsh-dream-memory
  ```

- 下面这两条 GitHub 地址都装进过一个空的 `DSH_HOME`，`dsh --profile headless --dump-config` 里有 `# == dsh-dream-memory`。git 那条整段要加引号：

  ```bash
  dsh plugin --profile headless add https://github.com/zhiwenC125/dream-memory-repro/releases/download/dsh-dream-memory-v0.1.0/dsh-dream-memory-0.1.0.tgz
  ```

  ```bash
  dsh plugin --profile headless add 'git+https://github.com/zhiwenC125/dream-memory-repro.git#main&path:/plugins/dsh-dream-memory'
  ```

  从 Release 下载下来的 tgz 含有 README，没有 `__pycache__`。
- 装好 tgz 之后真的启动了一次：`dsh --profile headless "回复一个字：好"`。插件自己建了记忆目录，并把这句用户的话写进了 `transcripts/sessions/*.jsonl`。接着模型调用失败，错误是 `MISSING_CREDENTIAL`（没有 DeepSeek API key）。没有助手回复。没有看到模型调用 `memory_search`、`memory_write_note` 或其他记忆工具。
- 安装时 pnpm 会提示缺少 peer `@deepseek-ai/dsh-tools`。上面这次启动仍然加载了插件，工具模块用的是 dsh 自己带的那份。这个警告先留着，不要为了消掉它把该包改成普通依赖。

还没看到的：

- 模型会不会主动用这些记忆工具，会不会照注入的 `MEMORY.md` 做事。没有 API key，就不能这么说。
- 没有装进飞书机器人。那个机器人用的 profile 名字、dsh 版本、进程是不是一直开着，都不在这次检查里。
- dsh 如果和 0.3.0-rc.3 差得很多，接口可能对不上。
- 插件跑起来之后，Python 可能在安装目录旁边写出 `__pycache__`。那是解释器自己的缓存。发布用的 tgz 里没有这些文件。
