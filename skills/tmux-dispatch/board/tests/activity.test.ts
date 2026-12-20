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

import { nowLine, nowLabel } from '../hooks/register'

test('Now: working shows what was asked, answered shows the reply Summary, a menu shows its question', async () => {
  const mine = parseLog('- 2026-01-05 10:00 · web · asked: make the table\n- 2026-01-05 11:00 · web · done(abc): table done\n- 2026-01-05 12:00 · web · asked(← gpu): report outline', ['web', 'gpu'])
  expect(nowLine({ state: 'busy', task: '[dispatch header] report…' }, mine)).toBe('report outline')
  expect(nowLine({ state: 'busy', task: 'fix the post', by: 'user' }, mine)).toBe('fix the post')
  expect(nowLine({ state: 'busy', task: 'old request', by: 'self' }, mine.slice(0, 2))).toBe('table done')   // woke on its own: its last done
  expect(nowLine({ state: 'idle', task: 'x', reply: 'Long reply.\n\nSummary:\nMade the table.\nCommit abc.' }, mine)).toBe('Made the table. Commit abc.')
  expect(nowLine({ state: 'idle', task: 'x', reply: 'No summary.' }, mine.slice(0, 2))).toBe('table done')
  expect(nowLine({ state: 'idle', task: 'fix the post', reply: 'Done.' })).toBe('done · fix the post')
  const restarted = parseLog('- 2026-01-05 11:00 · web · done(abc): saved, Claude exited\n- 2026-01-05 12:00 · web · note: restarted, carries on', ['web'])
  expect(nowLine({ state: 'busy', task: 'old', by: 'self' }, restarted)).toBe('restarted, carries on')   // a note after the last done wins
  expect([nowLabel('busy'), nowLabel('menu'), nowLabel('idle')]).toEqual(['Working', 'Done', 'Done'])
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

import { withBg } from '../hooks/register'

test('idle at the prompt with a background shell still running reads as working', async () => {
  const d = withBg({ state: 'idle', task: 'run exp A', step: 'Bash: old', bg: 1 })
  expect(d.state).toBe('busy')
  expect(nowLine(d)).toBe('run exp A')   // the request only, no step
  expect(withBg({ state: 'idle', bg: 0 }).state).toBe('idle')
  expect(withBg({ state: 'menu', bg: 2 }).state).toBe('menu')
})

test('background shells idle with no CPU for long read as waiting on the user', async () => {
  const d = withBg({ state: 'idle', task: 'run exp A', bg: 1, stalled: '1 background shell(s) 369m with no CPU' })
  expect(d.state).toBe('menu')
  expect(nowLine(d)).toBe('stuck? · 1 background shell(s) 369m with no CPU · run exp A')
  expect(withBg({ state: 'idle', bg: 1, stalled: '' }).state).toBe('busy')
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

import { usageLine } from '../hooks/register'

test('the usage line worker.py reads', async () => {
  const l = [{ kind: 'five_hour', percentUsed: 77.6, resetsAt: '2026-01-05T10:00:00Z' }, { kind: 'seven_day', percentUsed: 25 }]
  expect(usageLine(l, 1_767_600_000_000)).toBe('78 1767607200 25 - 1767600000')
  expect(usageLine([], 1000)).toBe('- - - - 1')
})

import { cells } from '../hooks/register'
test('a ledger line goes to the worker with that exact name before one sharing its short name', () => {
  expect(parseLog('- 2026-01-05 03:11 · lab-survey · note: carries on', ['lab-xray', 'lab-survey'])[0]?.who).toBe('lab-survey')
})
test('cells counts Hangul as two terminal columns', () => {
  expect(cells('Now 학습')).toBe(8)
})

import { jobLine, running } from '../hooks/register'
test('Claude idle with a live Still running job: badge stays BREAK, the label says Running, late? once its eta passed', async () => {
  const job = { where: 'pid=42', pid: 42, what: 'M3 training', eta: '14:30', alive: true }
  const d = withBg({ state: 'idle', task: 'train M3', reply: 'Started.\n\nSummary:\nTraining started.', bg: 0, job })
  expect([d.state, running(d), nowLabel(d.state, running(d))]).toEqual(['idle', true, 'Running'])
  const at = (hm: string) => new Date(2026, 0, 5, +hm.slice(0, 2), +hm.slice(3)).getTime()  // local time
  expect(jobLine(job, at('13:00'))).toBe('M3 training · 14:30')
  expect(jobLine(job, at('15:00'))).toBe('M3 training · 14:30 · late?')
  expect(nowLine(d).startsWith('M3 training · 14:30')).toBe(true)
  expect(nowLabel('busy', true)).toBe('Working')                         // Claude working wins
  const ended = { state: 'idle', task: 'train M3', reply: 'Started.\n\nSummary:\nTraining started.', job: { ...job, alive: false } }
  expect([running(ended), nowLabel(ended.state, running(ended)), nowLine(ended)]).toEqual([false, 'Done', 'Training started.'])
  // status sends job {} without a Still running line (cards went OFFLINE on j.eta)
  const none = { state: 'idle', reply: 'Summary:\nDone.', job: {} as never }
  expect([running(none), nowLine(none)]).toEqual([false, 'Done.'])
  expect(jobLine({ where: 'pid=7', what: 'python train.py', eta: undefined as never, alive: true })).toBe('python train.py')
  const far = { state: 'idle', job: { where: 'gpu-box:pid=4242', what: 'rsync results back', eta: '06:10', alive: null } }
  expect([running(far), jobLine(far.job, at('05:00'))]).toEqual([true, 'rsync results back · 06:10 · unchecked'])
})
import { look, labelColor } from '../hooks/register'
test('the Now label has its own color: Working orange, Running blue, Done green', () => {
  expect(['Working', 'Running', 'Done'].map(labelColor)).toEqual(['claude', 'suggestion', 'success'])
})
test("Claude's badge reads WORKING or BREAK, a question screen Need!", () => {
  expect([look.busy.label, look.idle.label, look.menu.label]).toEqual([' WORKING ', ' BREAK ', ' Need! '])
})

import { openDecisions, decisionLine } from '../hooks/register'
test("dispatch's pending lines stay open until a decided line names the same thing", () => {
  const md = [
    '- 2026-01-05 05:00 · dispatch · pending: when to release',
    '- 2026-01-05 05:01 · dispatch · pending: survey model',
    '- 2026-01-05 05:02 · web · note: pending: not dispatch',
    '- 2026-01-05 05:03 · dispatch · decided: when to release → tomorrow',
  ].join('\n')
  const list = parseLog(md, ['web', 'dispatch'])
  expect(list.map(e => e.kind)).toEqual(['pending', 'pending', 'note', 'decided'])
  expect(openDecisions(list)).toEqual(['survey model'])
  expect(decisionLine(openDecisions(list))).toBe('1 pending · survey model')
  expect(openDecisions(list.slice(0, 2))).toEqual(['when to release', 'survey model'])
})

import { openJobs, jobsLine, dispatchNow } from '../hooks/register'
test("dispatch's job lines stay open until a job done names the same thing; several at once, late? each", () => {
  const md = [
    '- 2026-12-20 15:00 · dispatch · job: fetching checkpoints · 15:40',
    '- 2026-12-20 15:01 · dispatch · job: copying data · 16:10',
    '- 2026-12-20 15:02 · dispatch · job: finished one · 15:05',
    '- 2026-12-20 15:05 · xray · note: job: not dispatch · 15:00',
    '- 2026-12-20 15:06 · dispatch · job done: finished one',
  ].join('\n')
  const list = parseLog(md, ['xray', 'dispatch'])
  expect(list.map(e => e.kind)).toEqual(['job', 'job', 'job', 'note', 'job done'])
  const jobs = openJobs(list)
  expect(jobs).toEqual([{ what: 'fetching checkpoints', eta: '15:40' }, { what: 'copying data', eta: '16:10' }])
  const at = new Date(2026, 11, 20, 15, 50).getTime() // 15:50 local: the first is past its eta
  expect(jobsLine(jobs, at)).toBe('2 running · fetching checkpoints · 15:40 · late?; copying data · 16:10')
  expect(dispatchNow('idle', ['model'], jobs.slice(1), at)).toBe('1 pending · model / 1 running · copying data · 16:10')
  expect(dispatchNow('waiting', ['model'], jobs, at)).toBe('waiting for your answer')
  expect(dispatchNow('idle', [], [], at)).toBe('waiting for your next request')
})

import { questionText } from '../hooks/register'
test('a Need! card shows every question and option from the state hook, numbered as choose counts', () => {
  const qs = [
    { header: 'Format', question: 'Which format should the results file use?', options: [{ label: 'Existing CSV (Recommended)', description: 'one row per run' }, { label: 'Wait for the other server' }] },
    { header: 'Subsets', question: 'Which subsets should it cover?', multiSelect: true, options: [{ label: 'test' }, { label: 'all' }] },
  ]
  expect(questionText(qs)).toBe(
    '1/2 Format — Which format should the results file use?\n  1. Existing CSV (Recommended) — one row per run\n  2. Wait for the other server\n\n' +
    '2/2 Subsets — Which subsets should it cover? (several allowed)\n  1. test\n  2. all')
  expect(questionText([{ question: 'Run it?', options: [{ label: 'Yes' }] }])).toBe('Run it?\n  1. Yes')   // one question: no 1/1
})
