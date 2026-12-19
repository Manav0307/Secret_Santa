import type { ExchangeView } from '../../api/types'
import type { TabId } from '../../features/workspace/tabs'

/** What every workspace tab receives from the frame. */
export interface TabProps {
  view: ExchangeView
  /** The exchange's own timezone (falls back to the viewer's). */
  timeZone: string
  openTab: (tab: TabId) => void
}
