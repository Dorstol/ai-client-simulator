import { createPoller, type Poller, type PollerOptions } from '~/utils/poller'

type PollingOptions = Omit<PollerOptions, 'isHidden' | 'onVisibilityChange'>

function onVisibilityChange(listener: () => void): () => void {
  document.addEventListener('visibilitychange', listener)
  return () => document.removeEventListener('visibilitychange', listener)
}

/**
 * A poller tied to the page's visibility and to the calling component: it pauses in a hidden
 * tab and stops, aborting any pending request, when the component unmounts. Call `start()` from
 * `onMounted`, so polling only ever runs in the browser.
 */
export function usePolling(options: PollingOptions): Poller {
  const poller = createPoller({
    ...options,
    isHidden: () => import.meta.client && document.visibilityState === 'hidden',
    onVisibilityChange,
  })
  onScopeDispose(() => poller.stop())
  return poller
}
