// dsh-dream-memory: DeepSeek Harness bundle that wraps the Python dream_memory package.
// Plain JavaScript (ESM), no build step, so it can be installed from a local path or tarball.
import { spawn } from 'node:child_process'
import { statSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineTool } from '@deepseek-ai/dsh-tools'

const HERE = dirname(fileURLToPath(import.meta.url))

export const name = 'dsh-dream-memory'
export const inject = ['tools', 'systemPrompt']

function expandHome(p) {
  if (!p) return p
  if (p === '~') return homedir()
  if (p.startsWith('~/')) return join(homedir(), p.slice(2))
  return p
}

function resolveConfig(config = {}) {
  const env = process.env
  return {
    memoryRoot: resolve(expandHome(config.memoryRoot || env.DREAM_MEMORY_ROOT || '~/.dsh/dream-memory')),
    python: config.python || env.DREAM_MEMORY_PYTHON || 'python3',
    pythonPath: expandHome(config.pythonPath || env.DREAM_MEMORY_PY_PATH || ''),
    captureTranscripts: config.captureTranscripts !== false,
    injectMemory: config.injectMemory !== false,
    dreamOnIdle: config.dreamOnIdle !== false,
    idleSeconds: Number(config.idleSeconds ?? 300),
    idleCheckSeconds: Number(config.idleCheckSeconds ?? 60),
    timeoutMs: Number(config.timeoutMs ?? 120000),
  }
}

export function callBridge(cfg, op, args = {}) {
  return new Promise((resolvePromise, reject) => {
    const env = { ...process.env }
    if (cfg.pythonPath) env.DREAM_MEMORY_PY_PATH = cfg.pythonPath
    const child = spawn(cfg.python, [join(HERE, 'python', 'bridge.py'), op], { env, stdio: ['pipe', 'pipe', 'pipe'] })
    let out = ''
    let err = ''
    const timer = setTimeout(() => { child.kill('SIGKILL') }, cfg.timeoutMs)
    child.stdout.on('data', (d) => { out += d })
    child.stderr.on('data', (d) => { err += d })
    child.on('error', (e) => { clearTimeout(timer); reject(e) })
    child.on('close', (code) => {
      clearTimeout(timer)
      let parsed
      try { parsed = JSON.parse(out) } catch { return reject(new Error(('bridge ' + op + ' exited ' + code + ': ' + (err || out)).trim())) }
      if (!parsed.ok) return reject(new Error(parsed.error || ('bridge ' + op + ' failed')))
      resolvePromise(parsed.result)
    })
    child.stdin.end(JSON.stringify({ root: cfg.memoryRoot, ...args }))
  })
}

function blockText(content) {
  if (!Array.isArray(content)) return ''
  const parts = []
  for (const b of content) {
    if (!b || typeof b !== 'object') continue
    if (b.type === 'text' && typeof b.text === 'string') parts.push(b.text)
    else if (Array.isArray(b.content)) parts.push(blockText(b.content))
  }
  return parts.join('\n').trim()
}

function clip(s, n = 4000) {
  s = String(s ?? '')
  return s.length > n ? s.slice(0, n) + ' …[truncated]' : s
}

// Map one dsh session event to a dream_memory transcript record (or null to skip).
export function mapSessionEvent(event) {
  const d = event?.data ?? {}
  switch (event?.type) {
    case 'user/message': {
      const kind = d.source?.kind
      if (kind && kind !== 'user') return null // skip plugin-injected context
      const text = blockText(d.content)
      return text ? { actor: 'user', type: 'message', content: { text: clip(text), dsh_event: event.type } } : null
    }
    case 'assistant/message': {
      const text = blockText(d.message?.content)
      return text ? { actor: 'agent', type: 'message', content: { text: clip(text), dsh_event: event.type } } : null
    }
    case 'tool/call':
      if (String(d.name || '').startsWith('memory_')) return null
      return { actor: 'agent', type: 'tool_call', content: { tool: d.name, arguments: clip(d.arguments, 2000), call_id: d.callId, dsh_event: event.type } }
    case 'tool/result': {
      const text = blockText(d.message?.content)
      return { actor: 'tool', type: d.error ? 'tool_error' : 'tool_result', content: { text: clip(text), error: d.error ?? null, dsh_event: event.type } }
    }
    default:
      return null
  }
}

const jsonOut = {
  schema: { type: 'string' },
  render: (_args, value) => [{ type: 'text', text: value }],
}

export function apply(ctx, config = {}) {
  const cfg = resolveConfig(config)
  const log = (...a) => { if (process.env.DREAM_MEMORY_DEBUG) console.error('[dsh-dream-memory]', ...a) }

  // Cached MEMORY.md text for the synchronous system-prompt provider.
  let injectedCache = ''
  let injectedMtime = 0
  const memoryMd = join(cfg.memoryRoot, 'MEMORY.md')
  const refreshInjected = async () => {
    try {
      const r = await callBridge(cfg, 'injected')
      injectedCache = r.text || ''
      try { injectedMtime = statSync(memoryMd).mtimeMs } catch { injectedMtime = 0 }
    } catch (e) { log('injected refresh failed', e.message) }
  }
  const ready = callBridge(cfg, 'init').then(refreshInjected).catch((e) => log('init failed', e.message))

  if (cfg.injectMemory) {
    ctx.systemPrompt.section({
      name: 'dream-memory:memory-md',
      order: 50,
      interpolate: false,
      text: () => {
        try {
          const m = statSync(memoryMd).mtimeMs
          if (m !== injectedMtime) { injectedMtime = m; refreshInjected() }
        } catch {}
        if (!injectedCache.trim()) return ''
        return '# Long-term memory (dream-memory MEMORY.md)\n\n' + injectedCache.trim()
      },
    })
  }

  const tool = (def) => ctx.tools.register(defineTool({ ...def, output: jsonOut }))

  tool({
    name: 'memory_search',
    description: 'Search long-term memory (past transcripts, memory notes, wiki pages) for a query. Returns matching entries with pointers.',
    parameters: {
      query: { type: 'string', required: true, description: 'Search text' },
      k: { type: 'number', description: 'Max hits per layer (default 5)' },
    },
    async execute(args) {
      await ready
      return JSON.stringify(await callBridge(cfg, 'search', { query: args.query, k: args.k ?? 5 }))
    },
  })

  tool({
    name: 'memory_read',
    description: 'Read one memory entry by pointer, e.g. notes:note_xxx, wiki:pages/slug, transcript:<session>#<event>.',
    parameters: { pointer: { type: 'string', required: true, description: 'Pointer returned by memory_search' } },
    async execute(args) {
      await ready
      return JSON.stringify(await callBridge(cfg, 'read', { pointer: args.pointer }))
    },
  })

  tool({
    name: 'memory_write_note',
    description: 'Write a long-term memory note (a fact, rule, plan, warning or preference worth remembering). Cite source pointers when available.',
    parameters: {
      title: { type: 'string', required: true },
      claim: { type: 'string', required: true, description: 'The statement to remember' },
      kind: { type: 'string', description: 'fact | rule | plan | warning | preference (default fact)' },
      status: { type: 'string', description: 'hypothesis | tested | verified (default hypothesis)' },
      sources: { type: 'array', items: { type: 'string' }, description: 'Source pointers' },
      tags: { type: 'array', items: { type: 'string' } },
    },
    async execute(args, exec) {
      await ready
      const sid = exec?.agent?.session?.id ?? exec?.agent?.id ?? 'dsh_tool'
      const r = await callBridge(cfg, 'note_write', { ...args, session_id: String(sid) })
      await refreshInjected()
      return JSON.stringify(r)
    },
  })

  tool({
    name: 'memory_dream',
    description: 'Run the offline Dreaming pass now: correct notes, update the wiki, promote into MEMORY.md. Returns the run report.',
    parameters: {
      goals: { type: 'array', items: { type: 'string' }, description: 'Optional goals for goal-oriented evolution' },
    },
    async execute(args) {
      await ready
      const r = await callBridge(cfg, 'dream', { goals: args.goals ?? [] })
      await refreshInjected()
      return JSON.stringify(r)
    },
  })

  tool({
    name: 'memory_rollback',
    description: 'List Dreaming snapshots, or restore memory from a snapshot id.',
    parameters: { snapshot: { type: 'string', description: 'Snapshot id to restore; omit to list' } },
    async execute(args) {
      await ready
      const r = await callBridge(cfg, 'rollback', args.snapshot ? { snapshot: args.snapshot } : { list: true })
      await refreshInjected()
      return JSON.stringify(r)
    },
  })

  // Capture dsh session events into L0 transcripts.
  if (cfg.captureTranscripts) {
    const queues = new Map()
    ctx.on('session/event', (session, event) => {
      const rec = mapSessionEvent(event)
      if (!rec) return
      const sid = String(session?.id ?? 'dsh_unknown')
      const prev = queues.get(sid) ?? Promise.resolve()
      const next = prev.then(() => ready).then(() => callBridge(cfg, 'log', { session_id: sid, ...rec }))
        .then(() => callBridge(cfg, 'touch'))
        .catch((e) => log('capture failed', e.message))
      queues.set(sid, next)
    })
  }

  // Idle-triggered Dreaming: periodically ask the Python scheduler whether the
  // memory root has been idle long enough; it runs Dreaming when so.
  if (cfg.dreamOnIdle && cfg.idleCheckSeconds > 0) {
    const timer = setInterval(() => {
      ready.then(() => callBridge(cfg, 'schedule', { mode: 'idle', idle_seconds: cfg.idleSeconds }))
        .then((r) => { if (r?.triggered) return refreshInjected() })
        .catch((e) => log('idle check failed', e.message))
    }, cfg.idleCheckSeconds * 1000)
    timer.unref?.()
    ctx.effect(() => () => clearInterval(timer))
  }
}
