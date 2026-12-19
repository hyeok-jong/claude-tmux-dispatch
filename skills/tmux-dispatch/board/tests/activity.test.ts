import { expect, test } from 'claude-code/testing'
import { activity } from '../hooks/register'

test('picks the line that says what the worker is doing', async () => {
  expect(activity('busy', ['● text', '· Sprouting… (45s · thinking)', '❯'])).toBe('· Sprouting… (45s · thinking)')
  expect(activity('idle', ['✻ Sautéed for 28s · done 1:37 AM', '❯'])).toBe('✻ Sautéed for 28s · done 1:37 AM')
  expect(activity('menu', ['Do you want to run this?', '❯ 1. Yes'])).toBe('Do you want to run this?')
})

import { parseLog } from '../hooks/register'

test('reads the ledger into timeline entries', async () => {
  const md = [
    '# dispatch ledger',
    '- 2026-01-05 01:44 · web · done(commit 2de1f61): fixed the login redirect',
    '- 2026-01-05 01:45 UTC+0900 · asked: compare the two benchmark runs',
    '- 2026-01-05 01:46 · gpu · asked: train the baseline',
  ].join('\n')
  const list = parseLog(md, ['gpu-box', 'web-app', 'docs-site'])
  expect(list.length).toBe(3)
  expect(list[0]).toEqual({ time: '01-05 01:44', who: 'web-app', kind: 'done', text: 'fixed the login redirect', from: '' })
  expect(list[1]?.kind).toBe('asked')
  expect(list[1]?.who).toBe('')
  expect(list[2]).toEqual({ time: '01-05 01:46', who: 'gpu-box', kind: 'asked', text: 'train the baseline', from: '' })
})

test('an arrow comes from the (← x) mark', async () => {
  const [a] = parseLog('- 2026-01-05 02:00 · docs · asked(← gpu): write up the results', ['gpu-box', 'web-app', 'docs-site'])
  expect(a?.from).toBe('gpu-box')
  expect(a?.text).toBe('write up the results')
})

import { mascot } from '../hooks/register'

test('the mascot walks only while busy', async () => {
  expect(mascot('idle', 0)).toEqual(mascot('idle', 1))
  expect(mascot('busy', 0)[2]).not.toBe(mascot('busy', 1)[2])
  expect(mascot('busy', 0).length).toBe(3)
})

import { shortModel } from '../hooks/register'

test('model ids read short', async () => {
  expect(shortModel('claude-opus-5-5')).toBe('Opus 5.5')
  expect(shortModel('claude-sonnet-4-5-20250929')).toBe('Sonnet 4.5')
  expect(shortModel(undefined)).toBe('')
})

test('a status line is not what the worker is doing', async () => {
  expect(activity('idle', ['● Done, pushed abc123.', '● full  $0.00  0s', '❯'])).toBe('● Done, pushed abc123.')
  expect(activity('idle', ['● full  $0.00  0s', '❯'])).toBe('idle')
})

import { nowLine } from '../hooks/register'

test('Now shows the request, plus the step while busy, and the question on a menu', async () => {
  expect(nowLine({ state: 'idle', screen: ['✻ Cooked for 3m'], task: 'fix the post', step: 'Bash: deploy' })).toBe('done · fix the post')
  expect(nowLine({ state: 'busy', screen: [], task: 'fix the post', step: 'Bash: deploy' })).toBe('fix the post — Bash: deploy')
  expect(nowLine({ state: 'menu', screen: ['Do you want to run this?'], task: 'x' })).toBe('Do you want to run this?')
  expect(nowLine({ state: 'idle', screen: ['✻ Sautéed for 28s · done 1:37 AM'] })).toBe('✻ Sautéed for 28s · done 1:37 AM')
})

test('idle Now says when the worker is asking you something', async () => {
  expect(nowLine({ state: 'idle', task: 'fix bug', reply: 'Fixed.\n\nRelease 0.14.67-beta?' })).toBe('asks · Release 0.14.67-beta?')
})

import { arrange } from '../hooks/register'

test('groups keep board numbers, members gather at the first one, the lead only gets a star', async () => {
  const list = ['gpu', 'docs', 'api', 'eval'].map(name => ({ name }))
  const out = arrange(list, [{ name: 'model', lead: 'eval', workers: ['gpu', 'api', 'eval', 'gone'] }])
  expect(out.map(o => [o.r.name, o.n])).toEqual([['gpu', 1], ['api', 3], ['eval', 4], ['docs', 2]])
  expect(out[0]?.header).toBe('▾ model · 3')
  expect(out[2]?.lead).toBe(true)
  expect(arrange(list).map(o => o.n)).toEqual([1, 2, 3, 4])
})

import { shown, sig } from '../hooks/register'

test('a finished reply stays waiting until its card is opened', async () => {
  const r = { name: 'web', state: 'idle', reply: 'done' }
  expect(shown(r, {}).state).toBe('idle') // not tracked yet: the pane just started
  expect(shown(r, { web: sig('older') }).state).toBe('menu')
  expect(shown(r, { web: sig('done') }).state).toBe('idle')
  expect(shown({ ...r, state: 'busy' }, { web: sig('older') }).state).toBe('busy')
})

import { withBg } from '../hooks/register'

test('idle at the prompt with a background shell still running reads as working', async () => {
  const d = withBg({ state: 'idle', task: 'run exp A', step: 'Bash: old', bg: 1 })
  expect(d.state).toBe('busy')
  expect(nowLine(d)).toBe('run exp A — 1 running in background')
  expect(withBg({ state: 'idle', bg: 0 }).state).toBe('idle')
  expect(withBg({ state: 'menu', bg: 2 }).state).toBe('menu')
})

test('background shells idle with no CPU for long read as waiting on the user', async () => {
  const d = withBg({ state: 'idle', task: 'run exp A', bg: 1, stalled: '1 background shell(s) 369m with no CPU' })
  expect(d.state).toBe('menu')
  expect(nowLine(d)).toBe('stuck? · 1 background shell(s) 369m with no CPU · run exp A')
  expect(withBg({ state: 'idle', bg: 1, stalled: '' }).state).toBe('busy')
})

import { unseen } from '../hooks/register'

test('a reply stays unconfirmed until Mark read stores its signature', async () => {
  const r = { name: 'web', state: 'idle', reply: 'done' }
  expect(unseen(r, { web: sig('older') })).toBe(true)
  expect(unseen(r, { web: sig('done') })).toBe(false)
  expect(unseen(r, {})).toBe(false)
  expect(unseen({ ...r, state: 'busy' }, { web: sig('older') })).toBe(false)
  expect(unseen(r, { web: '' })).toBe(true) // Mark unread stores '' and the reply reads WAITING again
})

import { usageColor, usageText } from '../hooks/register'

test('shows a worker\'s account limits', async () => {
  expect(usageText({ five: 78, week: 25 })).toBe('5h 78% · Week 25%')
  expect(usageText({ week: 25 })).toBe('Week 25%')
  expect(usageText(undefined)).toBe('')
  expect(usageColor({ five: 40, week: 25 })).toBe('success')
  expect(usageColor({ five: 70 })).toBe('warning')
  expect(usageColor({ five: 10, week: 92 })).toBe('error')
})

import { afterConfirm } from '../hooks/register'

test('Mark read closes the confirmed card\'s reply and ledger', async () => {
  expect(afterConfirm({ open: 'web', density: 1 }, 'web', false)).toEqual({ open: '', density: 1 })
  expect(afterConfirm({ open: 'web' }, 'web', true)).toEqual({ open: 'web' })   // Mark unread keeps it open
  expect(afterConfirm({ open: 'all' }, 'web', false)).toEqual({ open: 'all' })    // another view stays
})

import { usageLine } from '../hooks/register'

test('the usage line worker.py reads', async () => {
  const l = [{ kind: 'five_hour', percentUsed: 77.6, resetsAt: '2026-01-05T10:00:00Z' }, { kind: 'seven_day', percentUsed: 25 }]
  expect(usageLine(l, 1_767_600_000_000)).toBe('78 1767607200 25 - 1767600000')
  expect(usageLine([], 1000)).toBe('- - - - 1')
})

import { ledgerTask } from '../hooks/register'
test('Now uses the last ledger "asked" summary', () => {
  const md = '- 2026-01-05 10:00 · web · asked: fix login\n- 2026-01-05 11:00 · web · done(abc): fixed\n- 2026-01-05 12:00 · web · asked: write release notes'
  const list = parseLog(md, ['web', 'gpu'])
  expect(ledgerTask(list, 'web')).toBe('write release notes')
  expect(ledgerTask(list, 'gpu')).toBeUndefined()
})

import { cells } from '../hooks/register'
test('cells counts Hangul as two terminal columns', () => {
  expect(cells('Now 학습')).toBe(8)
})
