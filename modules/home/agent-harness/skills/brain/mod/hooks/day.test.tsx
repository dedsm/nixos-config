import { expect, test } from 'claude-code/testing'

import golden from '../fixtures/day'
import plain from '../fixtures/day-plain'
import snapshot from '../snapshots/day.pane'

const PANE = {
  plugin: 'brain-day',
  component: 'Pane',
  requestId: 'brain-day',
  props: {
    title: 'Day',
    isFocused: false,
    bodyColumns: 100,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 40 },
    view: {},
  },
} as const

const result = (stdout: string, exitCode = 0, stderr = '') => ({
  value: { exitCode, stdout, stderr, isStdoutTruncated: false, isStderrTruncated: false },
})

// Starts a session whose `brain day --json` answers `answer`, mounts the pane
// and resolves every Text on it, top to bottom.
const paneTexts = async ($: any, on: any, answer: any, surface = 'terminal') => {
  engine(on, () => answer)
  await $.session.start({ cwd: '/', surface, isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface })
  const texts = (await ui.findAll({ type: 'Text' })).map((t: any) => t.text)
  return { ui, texts }
}

const PROMPT = {
  plugin: 'brain-day',
  component: 'AbovePrompt',
  surface: 'terminal',
  props: { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 5, bodyColumns: 100, scroll: { offset: 0, bodyRows: 5 }, view: {} } as any,
} as const

// Every Text of the prompt line, left to right.
const promptTexts = async ($: any) => {
  const ui = await $.ui.mount(PROMPT)
  const texts = (await ui.findAll({ type: 'Text' })).map((t: any) => t.text)
  await ui.unmount()
  return texts
}

// What the engine answers beneath the mod.
const engine = (on: any, answer: any) => {
  on('command.register', () => ({ value: { command: 'day' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('clock.every', () => ({ value: undefined }))
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  on('process.run', answer)
}

// For a test that runs no drawing: nothing stored, every write accepted.
const emptyState = (on: any) => {
  on('state.get', () => ({ value: { value: undefined, version: 0 } }))
  on('state.set', () => ({ value: { isSet: true, version: 1 } }))
}

// Lets the fetches the mod left running finish.
declare const setTimeout: (fn: () => void, ms: number) => unknown
const settle = () => new Promise<void>(resolve => setTimeout(resolve, 0))

const doc = (patch: any) => ({ ...golden, ...patch })

for (const surface of ['terminal', 'desktop'] as const) {
  test(`the golden document renders to its snapshot on ${surface}`, async ($, on) => {
    const { ui, texts } = await paneTexts($, on, result(JSON.stringify(golden)), surface)
    expect(texts).toEqual(snapshot)
    await ui.unmount()
  })
}

test('an unknown major renders the rebuild message, on the pane and the prompt line', async ($, on) => {
  const { ui, texts } = await paneTexts($, on, result(JSON.stringify(doc({ schema: 'brain.day/2' }))))
  expect(texts).toEqual(['brain day schema 2 not supported — rebuild', `generated_at: ${golden.generated_at}`])
  await ui.unmount()
  expect(await promptTexts($)).toEqual(['brain day schema 2 not supported — rebuild'])
})

test('a document missing a key renders an error with its generated_at, on the pane and the prompt line', async ($, on) => {
  const { sections: _, ...broken } = golden as any
  const { ui, texts } = await paneTexts($, on, result(JSON.stringify(broken)))
  expect(texts).toEqual(['brain day document malformed', `generated_at: ${golden.generated_at}`])
  await ui.unmount()
  expect(await promptTexts($)).toEqual(['brain day document malformed'])
})

test("a plain store's document draws its encryption token", async ($, on) => {
  const token = (plain.tokens as any[]).find(t => t.key === 'encryption')
  const { ui, texts } = await paneTexts($, on, result(JSON.stringify(plain)))
  expect(texts).toEqual([
    plain.summary.line,
    `generated_at: ${plain.generated_at}`,
    `encryption: ${token.detail} — ${token.remedy}`,
  ])
  await ui.unmount()
})

test('the no-store document shows its line only', async ($, on) => {
  const none = doc({
    store: null,
    limits: [],
    pick: [],
    sections: Object.fromEntries(Object.keys(golden.sections).map(k => [k, []])),
    summary: { ...golden.summary, balance: { ...golden.summary.balance, line: null }, line: 'no brain store' },
  })
  const { ui, texts } = await paneTexts($, on, result(JSON.stringify(none)))
  expect(texts).toEqual(['no brain store', `generated_at: ${golden.generated_at}`])
  await ui.unmount()
})

test('the locked document shows summary.line and nothing else', async ($, on) => {
  const line = 'store locked — brain encrypt --unlock'
  const locked = doc({
    store: { ...golden.store, version: null },
    limits: [],
    pick: [],
    sections: Object.fromEntries(Object.keys(golden.sections).map(k => [k, []])),
    sources: { ...golden.sources, encryption: { state: 'locked', detail: 'brain encrypt --unlock' } },
    summary: { ...golden.summary, balance: { ...golden.summary.balance, line: null }, line },
  })
  const { ui, texts } = await paneTexts($, on, result(JSON.stringify(locked)))
  expect(texts).toEqual([line, `generated_at: ${golden.generated_at}`])
  await ui.unmount()
})

test('a sensitive item is collapsed until expanded', async ($, on) => {
  const secret = { ...golden.sections.overdue[0], title: 'Private thing', sensitive: true }
  const withSecret = doc({
    summary: { ...golden.summary, sensitive: 1 },
    pick: [],
    sections: { ...golden.sections, overdue: [secret] },
  })
  const { ui, texts } = await paneTexts($, on, result(JSON.stringify(withSecret)))
  expect(texts.join('\n')).not.toContain('Private thing')
  expect(texts).toContain('1 sensitive item')
  await ui.press({ key: 'sensitive' })
  const after = (await ui.findAll({ type: 'Text' })).map((t: any) => t.text)
  expect(after.join('\n')).toContain('Private thing')
  await ui.unmount()
})

test('a failed run shows the first stderr line', async ($, on) => {
  const { ui, texts } = await paneTexts($, on, result('', 2, 'brain: boom\nsecond line'))
  expect(texts[0]).toBe('brain: boom')
  expect(texts).toContain('generated_at: none')
  await ui.unmount()
})

test('invalid JSON shows the first stderr line, else a fixed message', async ($, on) => {
  const { ui, texts } = await paneTexts($, on, result('not json', 0, ''))
  expect(texts[0]).toBe('brain day printed invalid JSON')
  await ui.unmount()
})

test('the prompt line is summary.line verbatim', async ($, on) => {
  engine(on, () => result(JSON.stringify(golden)))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  expect(await promptTexts($)).toEqual([golden.summary.line])
})

test('after a failed refresh the prompt line shows the error before the old line', async ($, on) => {
  const answers = [result(JSON.stringify(golden)), result('', 2, 'brain: broke\nmore')]
  engine(on, () => answers.shift() ?? result('', 2, 'brain: broke'))
  on('tool.call', () => ({ result: {} }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await settle()
  await $.tool.call({ tool: 'Bash', command: 'brain set x status active' })
  await settle()
  expect(await promptTexts($)).toEqual(['brain: broke', golden.summary.line])
})

test('/day prints the CLI text', async ($, on) => {
  engine(on, () => result('the day text\n'))
  const out = await $.command.run({ command: 'day', args: '' } as any)
  expect(out.text).toBe('the day text\n')
})

test('a Bash call starting with brain or dstask refetches; others do not', async ($, on) => {
  let runs = 0
  emptyState(on)
  engine(on, () => {
    runs += 1
    return result(JSON.stringify(golden))
  })
  on('tool.call', () => ({ result: {} }))
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  expect(runs).toBe(0)
  await $.tool.call({ tool: 'Bash', command: 'brain set x status active' })
  await $.tool.call({ tool: 'Bash', command: 'dstask add y' })
  await settle()
  expect(runs).toBe(2)
})
