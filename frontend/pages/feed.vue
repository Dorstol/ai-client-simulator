<script setup lang="ts">
import EmptyFeed from '~/components/feed/EmptyFeed.vue'
import FeedFilters from '~/components/feed/FeedFilters.vue'
import FeedRow from '~/components/feed/FeedRow.vue'
import OrderDetail from '~/components/feed/OrderDetail.vue'
import { useApiClient } from '~/composables/useApi'
import { ApiError } from '~/utils/api'
import {
  EMPTY_FILTERS,
  FEED_PAGE_SIZE,
  filtersFromRouteQuery,
  filtersToApiQuery,
  filtersToRouteQuery,
  hasActiveFilters,
  type EmptyFeedReason,
  type FeedFilterState,
  type FeedItem,
} from '~/utils/feed'
import { browserStorage } from '~/utils/tokens'
import { readFeedView, writeFeedView, type FeedView } from '~/utils/viewMode'

definePageMeta({ middleware: 'auth' })

const VIEWS: readonly FeedView[] = ['list', 'cards']
const CLOCK_TICK_MS = 60_000

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()
const api = useApiClient()

useHead(() => ({ title: t('feed.metaTitle') }))

type LoadState = 'loading' | 'ready' | 'error' | 'no-profile'

const state = ref<LoadState>('loading')
const refreshing = ref(false)
const items = ref<FeedItem[]>([])
const hasMore = ref(false)
const loadingMore = ref(false)
const moreFailed = ref(false)
const seenStacks = ref<string[]>([])
const view = ref<FeedView>('list')
const selected = ref<FeedItem | null>(null)
const now = ref(Date.now())

const feedPath = route.path
const filters = computed(() => filtersFromRouteQuery(route.query))
const apiFilters = computed(() => filtersToApiQuery(filters.value))

const emptyReason = computed<EmptyFeedReason | null>(() => {
  if (state.value === 'no-profile') return 'no-profile'
  if (state.value !== 'ready' || items.value.length > 0) return null
  return hasActiveFilters(filters.value) ? 'filtered' : 'exhausted'
})

const countLabel = computed(() => {
  const count = items.value.length
  return hasMore.value
    ? t('feed.countMore', { count }, count)
    : t('feed.count', { count }, count)
})

let controller: AbortController | null = null

function rememberStacks(batch: FeedItem[]): void {
  const stacks = new Set(seenStacks.value)
  for (const item of batch) for (const stack of item.stacks) stacks.add(stack)
  seenStacks.value = [...stacks]
}

function requestPage(offset: number, signal: AbortSignal): Promise<FeedItem[]> {
  return api.request<FeedItem[]>('/feed', {
    query: { ...apiFilters.value, limit: FEED_PAGE_SIZE, offset },
    signal,
  })
}

async function load(): Promise<void> {
  controller?.abort()
  const current = new AbortController()
  controller = current
  loadingMore.value = false
  moreFailed.value = false
  if (state.value === 'ready') refreshing.value = true
  else state.value = 'loading'
  try {
    const batch = await requestPage(0, current.signal)
    items.value = batch
    hasMore.value = batch.length === FEED_PAGE_SIZE
    rememberStacks(batch)
    state.value = 'ready'
  } catch (error) {
    if (current.signal.aborted) return
    if (error instanceof ApiError && error.code === 'FEED_PROFILE_REQUIRED') {
      items.value = []
      state.value = 'no-profile'
    } else {
      console.warn('[feed] could not load the feed', error)
      state.value = 'error'
    }
  } finally {
    if (controller === current) refreshing.value = false
  }
}

async function loadMore(): Promise<void> {
  const current = controller
  if (!current || loadingMore.value) return
  loadingMore.value = true
  moreFailed.value = false
  try {
    const batch = await requestPage(items.value.length, current.signal)
    const known = new Set(items.value.map((item) => item.library_order_id))
    items.value = [...items.value, ...batch.filter((item) => !known.has(item.library_order_id))]
    hasMore.value = batch.length === FEED_PAGE_SIZE
    rememberStacks(batch)
  } catch (error) {
    if (current.signal.aborted) return
    console.warn('[feed] could not load more orders', error)
    moreFailed.value = true
  } finally {
    if (controller === current) loadingMore.value = false
  }
}

function onFilters(next: FeedFilterState): void {
  void router.replace({ query: filtersToRouteQuery(next) })
}

function clearFilters(): void {
  onFilters({ ...EMPTY_FILTERS, stacks: [] })
}

function setView(next: FeedView): void {
  view.value = next
  writeFeedView(browserStorage, next)
}

function onClose({ stale }: { stale: boolean }): void {
  selected.value = null
  if (stale) void load()
}

async function onApplied(orderId: string): Promise<void> {
  // localePath() cannot resolve the order route until its page exists (Task 16) and would drop
  // the locale prefix, so build the prefix-strategy path directly.
  await navigateTo(`/${locale.value}/orders/${encodeURIComponent(orderId)}`)
}

watch(
  () => JSON.stringify(apiFilters.value),
  () => {
    // Leaving the page also changes the query; only this page's own URL reloads the feed.
    if (route.path === feedPath) void load()
  },
)

let clock: ReturnType<typeof setInterval> | undefined

onMounted(() => {
  view.value = readFeedView(browserStorage)
  clock = setInterval(() => {
    now.value = Date.now()
  }, CLOCK_TICK_MS)
  void load()
})

onBeforeUnmount(() => {
  clearInterval(clock)
  controller?.abort()
})
</script>

<template>
  <div class="feed">
    <header class="feed__head">
      <div class="feed__intro">
        <h1 class="feed__title">{{ t('feed.title') }}</h1>
        <p class="feed__lead">{{ t('feed.lead') }}</p>
      </div>
      <fieldset class="feed__view">
        <legend class="visually-hidden">{{ t('feed.view.label') }}</legend>
        <label
          v-for="option in VIEWS"
          :key="option"
          class="feed__view-option"
          :class="{ 'feed__view-option--active': view === option }"
        >
          <input
            type="radio"
            name="feed-view"
            class="visually-hidden"
            :value="option"
            :checked="view === option"
            @change="setView(option)"
          >
          <svg v-if="option === 'list'" viewBox="0 0 20 20" aria-hidden="true">
            <path d="M3 5h14M3 10h14M3 15h14" />
          </svg>
          <svg v-else viewBox="0 0 20 20" aria-hidden="true">
            <rect x="3" y="3" width="6" height="6" rx="1" />
            <rect x="11" y="3" width="6" height="6" rx="1" />
            <rect x="3" y="11" width="6" height="6" rx="1" />
            <rect x="11" y="11" width="6" height="6" rx="1" />
          </svg>
          <span>{{ t(`feed.view.${option}`) }}</span>
        </label>
      </fieldset>
    </header>

    <FeedFilters
      v-if="state !== 'no-profile'"
      :model-value="filters"
      :stack-options="seenStacks"
      @update:model-value="onFilters"
    />

    <p v-if="state === 'loading'" class="feed__status" role="status">{{ t('feed.loading') }}</p>

    <section v-else-if="state === 'error'" class="feed__error" role="alert">
      <h2 class="feed__error-title">{{ t('feed.error.title') }}</h2>
      <p>{{ t('feed.error.body') }}</p>
      <button type="button" class="button button--quiet feed__retry" @click="load">
        {{ t('feed.error.retry') }}
      </button>
    </section>

    <EmptyFeed v-else-if="emptyReason" :reason="emptyReason" @reset="clearFilters" />

    <section v-else class="feed__list" :aria-busy="refreshing">
      <p class="feed__count" aria-live="polite">{{ countLabel }}</p>
      <Transition name="feed-fade" mode="out-in">
        <div :key="view" class="feed__results" :class="`feed__results--${view}`">
          <div v-if="view === 'list'" class="feed__columns" aria-hidden="true">
            <span>{{ t('feed.columns.order') }}</span>
            <span>{{ t('feed.columns.terms') }}</span>
            <span class="feed__columns-market">
              {{ t('feed.columns.market') }}
              <SimTag />
            </span>
          </div>
          <ul class="feed__items">
            <li v-for="item in items" :key="item.library_order_id" class="feed__item">
              <FeedRow
                :item="item"
                :variant="view === 'list' ? 'row' : 'card'"
                :now="now"
                @open="selected = $event"
              />
            </li>
          </ul>
        </div>
      </Transition>
      <div v-if="hasMore || moreFailed" class="feed__more-wrap">
        <p v-if="moreFailed" class="feed__more-error" role="alert">{{ t('feed.error.body') }}</p>
        <button
          v-if="hasMore"
          type="button"
          class="button button--quiet feed__more"
          :disabled="loadingMore"
          :aria-busy="loadingMore"
          @click="loadMore"
        >
          {{ loadingMore ? t('feed.loadingMore') : t('feed.loadMore') }}
        </button>
      </div>
    </section>

    <OrderDetail
      v-if="selected"
      :item="selected"
      :now="now"
      @close="onClose"
      @applied="onApplied"
    />
  </div>
</template>

<style scoped>
.feed {
  display: grid;
  gap: var(--space-5);
}

.feed__head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4) var(--space-6);
}

.feed__intro {
  display: grid;
  gap: var(--space-2);
  max-width: 44rem;
}

.feed__title {
  font-size: clamp(var(--fs-36), 5vw, var(--fs-48));
  line-height: 1;
}

.feed__lead {
  max-width: 60ch;
  color: var(--ink-soft);
}

.feed__view {
  display: flex;
  margin: 0;
  padding: 0;
  border: 1px solid var(--rule);
  border-radius: var(--radius-control);
  background: var(--sheet);
  overflow: hidden;
}

.feed__view-option {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  min-height: 40px;
  padding-inline: var(--space-3);
  color: var(--ink-soft);
  font-size: var(--fs-14);
  font-weight: 500;
  cursor: pointer;
  transition: color var(--dur-fast) var(--ease-out);
}

.feed__view-option + .feed__view-option {
  border-left: 1px solid var(--rule);
}

.feed__view-option:hover {
  color: var(--ink);
}

.feed__view-option--active {
  color: var(--carbon);
  font-weight: 700;
  box-shadow: inset 0 -3px 0 var(--carbon);
}

.feed__view-option:has(input:focus-visible) {
  outline: 2px solid var(--carbon);
  outline-offset: -2px;
}

.feed__view-option svg {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.75;
  stroke-linecap: round;
}

.feed__status {
  padding: var(--space-6) 0;
  color: var(--ink-soft);
}

.feed__error {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  padding: var(--space-6) var(--space-5);
  border: 1px solid var(--rule);
  border-left: 4px solid var(--hard);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.feed__error-title {
  font-size: var(--fs-24);
}

.feed__list {
  display: grid;
  gap: var(--space-3);
  transition: opacity var(--dur-base) var(--ease-out);
}

.feed__list[aria-busy='true'] {
  opacity: 0.55;
}

.feed__count {
  color: var(--ink-soft);
  font-size: var(--fs-14);
  font-weight: 500;
}

.feed__items {
  margin: 0;
  padding: 0;
  list-style: none;
}

.feed__results--list {
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--rule);
  overflow: hidden;
}

.feed__results--list .feed__items {
  display: grid;
  gap: 1px;
}

.feed__columns {
  display: grid;
  grid-template-columns: var(--feed-columns);
  column-gap: var(--space-5);
  align-items: end;
  padding: var(--space-3) var(--space-4) var(--space-2) 0;
  background: var(--paper);
  color: var(--ink-soft);
  font-size: var(--fs-12);
  font-weight: 600;
}

.feed__columns > :first-child {
  grid-column: 2;
}

.feed__columns-market {
  display: inline-flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding-left: var(--space-4);
}

.feed__results--cards .feed__items {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(var(--card-min), 100%), 1fr));
  gap: var(--space-4);
}

.feed__more-wrap {
  display: grid;
  justify-items: center;
  gap: var(--space-2);
  padding-top: var(--space-3);
}

.feed__more-error {
  color: var(--hard);
  font-size: var(--fs-14);
}

.feed-fade-enter-active,
.feed-fade-leave-active {
  transition: opacity var(--dur-base) var(--ease-out);
}

.feed-fade-enter-from,
.feed-fade-leave-to {
  opacity: 0;
}

@media (max-width: 47.99rem) {
  .feed__columns {
    display: none;
  }
}
</style>
