export type FeedView = 'list' | 'cards'

export const FEED_VIEW_KEY = 'feed:view'

const DEFAULT_VIEW: FeedView = 'list'

// A remembered layout is a convenience: unreadable or blocked storage means the default view.
export function readFeedView(getStorage: () => Storage | null): FeedView {
  try {
    const stored = getStorage()?.getItem(FEED_VIEW_KEY)
    return stored === 'cards' || stored === 'list' ? stored : DEFAULT_VIEW
  } catch {
    return DEFAULT_VIEW
  }
}

export function writeFeedView(getStorage: () => Storage | null, view: FeedView): void {
  try {
    getStorage()?.setItem(FEED_VIEW_KEY, view)
  } catch {
    // The choice then lasts for this visit only.
  }
}
