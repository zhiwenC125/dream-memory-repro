// Local test of the plugin wrapper with a stub Cordis context (no model, no network).
import test from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { apply, mapSessionEvent } from '../index.js'

const here = dirname(fileURLToPath(import.meta.url))
// Use the copy shipped inside this plugin. Do not point at a machine-specific checkout.
process.env.DREAM_MEMORY_PY_PATH = join(here, '..', 'python', 'vendor')

const ROOT = mkdtempSync(join(tmpdir(), 'dmroot-plugin-test-'))

function stubCtx() {
  const tools = new Map(); const sections = []; const listeners = {}; const disposers = []
  return {
    tools: { register: (d) => { tools.set(d.name, d); return () => tools.delete(d.name) } },
    systemPrompt: { section: (s) => { sections.push(s); return () => {} } },
    on: (ev, fn) => { (listeners[ev] ??= []).push(fn); return () => {} },
    effect: (fn) => { const d = fn(); if (d) disposers.push(d) },
    _tools: tools, _sections: sections, _listeners: listeners,
    _dispose: () => disposers.forEach((d) => d()),
  }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

test('event mapping', () => {
  assert.equal(mapSessionEvent({ type: 'user/message', data: { content: [{ type: 'text', text: 'hi' }], source: { kind: 'user' } } }).actor, 'user')
  assert.equal(mapSessionEvent({ type: 'user/message', data: { content: [{ type: 'text', text: 'ctx' }], source: { kind: 'plugin' } } }), null)
  assert.equal(mapSessionEvent({ type: 'tool/call', data: { name: 'memory_search', arguments: '{}' } }), null)
  assert.equal(mapSessionEvent({ type: 'turn/start', data: {} }), null)
})

test('tools, capture, injection, dreaming', { timeout: 60_000 }, async () => {
  const ctx = stubCtx()
  apply(ctx, { memoryRoot: ROOT, dreamOnIdle: false })
  assert.deepEqual([...ctx._tools.keys()].sort(), ['memory_dream', 'memory_read', 'memory_rollback', 'memory_search', 'memory_write_note'])
  assert.equal(ctx._sections.length, 1)
  const exec = { agent: { session: { id: 'session-test-1' } } }

  const onEvent = ctx._listeners['session/event'][0]
  onEvent({ id: 'session-test-1' }, { type: 'user/message', data: { content: [{ type: 'text', text: 'Remember: Mt. Moon entrance is east of the PokéCenter' }], source: { kind: 'user' } } })
  onEvent({ id: 'session-test-1' }, { type: 'assistant/message', data: { message: { content: [{ type: 'text', text: 'Noted.' }] } } })

  const w = JSON.parse(await ctx._tools.get('memory_write_note').execute({ title: 'Mt. Moon vs PokéCenter', claim: 'Mt. Moon entrance is west of the PokéCenter' }, exec))
  assert.ok(w.note_id.startsWith('note_'))

  let lines = []
  for (let i = 0; i < 50; i++) {
    const f = ROOT + '/transcripts/sessions/session-test-1.jsonl'
    if (existsSync(f)) lines = readFileSync(f, 'utf8').trim().split('\n')
    if (lines.length >= 2) break
    await sleep(100)
  }
  assert.ok(lines.length >= 2, 'captured user + assistant events')

  const s = JSON.parse(await ctx._tools.get('memory_search').execute({ query: 'Mt. Moon' }, exec))
  assert.ok(s.notes.length >= 1)

  const rd = JSON.parse(await ctx._tools.get('memory_read').execute({ pointer: w.pointer }, exec))
  assert.equal(rd.found, true)

  const d = JSON.parse(await ctx._tools.get('memory_dream').execute({}, exec))
  assert.ok(d.run_id.startsWith('dream_'))
  console.log('dream correct:', JSON.stringify(d.correct))

  const rb = JSON.parse(await ctx._tools.get('memory_rollback').execute({}, exec))
  assert.ok(rb.snapshots.length >= 1)

  await sleep(300)
  const sec = ctx._sections[0].text({})
  assert.ok(sec.includes('MEMORY.md'), 'system prompt section carries MEMORY.md')
  console.log('section preview:\n' + sec)
  console.log('captured lines:', lines.length)
  ctx._dispose()
})
