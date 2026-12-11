// Pure drawing of a `brain day --json` document. Everything shown is a field of
// the document, printed as given: this file does no sorting, filtering,
// counting, thresholds or date arithmetic. The CLI decides; the mod prints.
import type { DayState } from '../types'

// The one document major the mod understands.
export const SUPPORTED_MAJOR = '1'

// "brain.day/1" -> "1"; anything else comes back whole, so the message names it.
export const majorOf = (schema: unknown): string => {
  const m = /^brain\.day\/(.+)$/.exec(String(schema))
  return m ? String(m[1]).split('.')[0] ?? '' : String(schema)
}

const isObject = (v: unknown): boolean => typeof v === 'object' && v !== null && !Array.isArray(v)

// Shape checks only (no counting, no sorting): every key the pane reads holds
// the contract's type. The CLI always prints them, so a failure is a CLI bug,
// drawn as an error rather than crashing the hook.
const isWellFormed = (doc: any): boolean => {
  if (!Array.isArray(doc.pick) || !Array.isArray(doc.limits) || !Array.isArray(doc.tokens)) return false
  if (!isObject(doc.sections) || !isObject(doc.summary) || !isObject(doc.summary.balance)) return false
  if (typeof doc.summary.line !== 'string') return false
  for (const p of doc.pick) if (!isObject(p) || !isObject(p.item)) return false
  for (const items of Object.values(doc.sections)) {
    if (!Array.isArray(items)) return false
    for (const it of items) if (!isObject(it)) return false
  }
  for (const t of doc.tokens) if (!isObject(t)) return false
  return true
}

// Why a document cannot be drawn, or null: a major this mod does not know (a
// new major may change what any field means, summary.line included), or a
// document that is not of the contract's shape.
export const docProblem = (doc: Record<string, any>): string | null => {
  const major = majorOf(doc.schema)
  if (major !== SUPPORTED_MAJOR) return `brain day schema ${major} not supported — rebuild`
  if (!isWellFormed(doc)) return 'brain day document malformed'
  return null
}

export const itemLine = (item: any): string => {
  const bits = [item.title]
  if (item.next) bits.push(`next: ${item.next}`)
  if (item.date) bits.push(item.date)
  return bits.join(' · ')
}

type Ui = { Box: any; Text: any; Button: any }

// The pane body. `isExpanded` reveals sensitive items; `toggle` flips it.
export const DayBody = (props: {
  ui: Ui
  state: DayState
  isExpanded: boolean
  toggle: () => void
}) => {
  const { ui, state, isExpanded, toggle } = props
  const { Box, Text, Button } = ui
  const doc = state.doc

  if (doc === null) {
    return (
      <Box flexDirection="column">
        {state.error !== null && <Text color="red">{state.error}</Text>}
        <Text dimColor>generated_at: none</Text>
      </Box>
    )
  }

  const problem = docProblem(doc)
  if (problem !== null) {
    return (
      <Box flexDirection="column">
        {state.error !== null && <Text color="red">{state.error}</Text>}
        <Text color="red">{problem}</Text>
        <Text dimColor>generated_at: {String(doc.generated_at ?? 'unknown')}</Text>
      </Box>
    )
  }

  const item = (it: any) =>
    it.sensitive && !isExpanded ? (
      <Text dimColor>1 sensitive item</Text>
    ) : (
      <Text>{itemLine(it)}</Text>
    )

  const sections: [string, any[]][] = Object.entries(doc.sections)
  const hasSensitive = doc.summary.sensitive > 0

  return (
    <Box flexDirection="column">
      {state.error !== null && <Text color="red">{state.error}</Text>}
      <Text bold>{doc.summary.line}</Text>
      <Text dimColor>generated_at: {doc.generated_at}</Text>
      {doc.tokens.map((t: any) =>
        t.key === 'encryption' ? (
          <Text color="yellow">
            {t.key}: {t.detail} — {t.remedy}
          </Text>
        ) : null,
      )}
      {doc.pick.map((p: any) => (
        <Box>
          <Text>
            {p.rank}. [{p.reason}]{' '}
          </Text>
          {item(p.item)}
        </Box>
      ))}
      {doc.limits.map((l: any) => (
        <Text>
          {l.key} {l.count}/{l.max}
          {l.over ? ' ⚠' : ''}
        </Text>
      ))}
      {doc.summary.balance.line !== null && <Text dimColor>{doc.summary.balance.line}</Text>}
      {sections.map(([name, items]) =>
        items.length === 0 ? null : (
          <Box flexDirection="column">
            <Text bold>{name}</Text>
            {items.map(it => (
              <Box paddingLeft={2}>
                {item(it)}
              </Box>
            ))}
          </Box>
        ),
      )}
      {hasSensitive && (
        <Button
          key="sensitive"
          label={isExpanded ? 'Hide sensitive' : 'Show sensitive'}
          onPress={toggle}
        />
      )}
    </Box>
  )
}

// The prompt line: summary.line verbatim, or what stops the document being
// drawn. After a failed refresh the error comes first, so a line from an older
// document never passes for a current one.
export const PromptLine = (props: { ui: Ui; state: DayState }) => {
  const { ui, state } = props
  const { Box, Text } = ui
  const doc = state.doc
  const problem = doc === null ? null : docProblem(doc)
  return (
    <Box flexDirection="column">
      {state.error !== null && <Text color="red">{state.error}</Text>}
      {problem !== null && <Text color="red">{problem}</Text>}
      {doc !== null && problem === null && <Text dimColor>{doc.summary.line}</Text>}
    </Box>
  )
}
