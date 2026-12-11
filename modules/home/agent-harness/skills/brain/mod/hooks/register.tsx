import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import type { DayState } from '../types'
import { DayBody, PromptLine } from './view'

const PANE = 'brain-day'
// The CLI this mod runs. brain.nix replaces this line with the store path of the
// CLI it builds, as it does for the SessionStart hooks: a session started by the
// desktop app may not have the profile on PATH, and another `brain` there would
// print another contract. The source tree (and its tests) run `brain` from PATH.
const BRAIN = 'brain'
const REFRESH_MS = 600000 // every 10 minutes

// Change a tag when the value's shape changes: it declines what an earlier
// version stored, which outlives a reload.
const noDay: DayState = { doc: null, error: null }
const day = atom({ plugin: 'brain-day', key: 'day' } as const, noDay, {
  shape: 'day-1',
})
const isExpanded = atom({ plugin: 'brain-day', key: 'isExpanded' } as const, false, {
  shape: 'expanded-1',
})

const firstLine = (text: string, fallback: string): string => {
  const line = (text.split('\n')[0] ?? '').trim()
  return line === '' ? fallback : line
}

// Runs `brain day --json` and stores what came back. The only input the mod has.
const refresh = async ($: any) => {
  try {
    const run = await $.process.run([BRAIN, 'day', '--json'], { timeoutMs: 30000 })
    if (run.exitCode !== 0) {
      const error = firstLine(run.stderr, `brain day exited ${run.exitCode}`)
      await update($, day, (s: DayState) => ({ doc: s.doc, error }))
      return
    }
    let doc: any
    try {
      doc = JSON.parse(run.stdout)
    } catch {
      await update($, day, (s: DayState) => ({
        doc: s.doc,
        error: firstLine(run.stderr, 'brain day printed invalid JSON'),
      }))
      return
    }
    await update($, day, () => ({ doc, error: null }))
  } catch (err) {
    const error = firstLine(String((err as Error)?.message ?? err), 'brain day could not run')
    await update($, day, (s: DayState) => ({ doc: s.doc, error }))
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'day', description: "Show the brain store's day (brain day)" })
    void $.ui.open({ id: PANE, title: 'Day' })
    void refresh($)
    $.clock.every(REFRESH_MS, () => refresh($))
    return next(e)
  })

  // /day: the CLI's own text, as printed.
  on('command.run', { command: 'day' }, async $ => {
    try {
      const run = await $.process.run([BRAIN, 'day'], { timeoutMs: 30000 })
      if (run.exitCode !== 0) return { text: firstLine(run.stderr, `brain day exited ${run.exitCode}`) }
      return { text: run.stdout }
    } catch (err) {
      return { text: firstLine(String((err as Error)?.message ?? err), 'brain day could not run') }
    }
  })

  // A brain or dstask command changes the day: refetch once it has run.
  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const ran = await next(e)
    if (/^\s*(brain|dstask)\s/.test(e.command)) void refresh($)
    return ran
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const ui = $.ui.resolve(e)
    const state = await read($, day)
    const expanded = await read($, isExpanded)
    return (
      <DayBody
        ui={ui}
        state={state}
        isExpanded={expanded}
        toggle={() => update($, isExpanded, (v: boolean) => !v)}
      />
    )
  })

  // The prompt line: summary.line verbatim (see PromptLine).
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const state = await read($, day)
    if (e.props.hasSurvey || (state.doc === null && state.error === null)) return next(e)
    return <PromptLine ui={$.ui.resolve(e)} state={state} />
  })
}
