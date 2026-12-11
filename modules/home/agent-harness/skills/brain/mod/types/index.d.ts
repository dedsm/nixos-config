// The mod's `$.state` contract. `doc` is the parsed `brain day --json` document
// as the CLI printed it (the mod reads it, never rewrites it); `error` is the
// first stderr line of the last failed fetch.
export type DayState = {
  doc: Record<string, any> | null
  error: string | null
}

declare module 'claude-code' {
  interface PluginState {
    'brain-day': {
      day: Shaped<DayState>
      isExpanded: Shaped<boolean>
    }
  }
}
