<script setup lang="ts">
import CaseCard from '~/components/portfolio/CaseCard.vue'
import { useApiClient } from '~/composables/useApi'
import type { Portfolio, PortfolioCase } from '~/utils/portfolio'

definePageMeta({ middleware: 'auth' })

type LoadState = 'loading' | 'ready' | 'error'
type CopyState = 'idle' | 'copied' | 'failed'

const { t } = useI18n()
const api = useApiClient()
const localePath = useLocalePath()
const requestUrl = useRequestURL()
const emptyId = useId()
const shareId = useId()
const casesId = useId()

useHead(() => ({ title: t('portfolio.metaTitle') }))

const state = ref<LoadState>('loading')
const portfolio = ref<Portfolio | null>(null)
const copyState = ref<CopyState>('idle')

const cases = computed(() => portfolio.value?.cases ?? [])
const published = computed(() => cases.value.filter((item) => item.is_public).length)
const publicPath = computed(() => {
  const slug = portfolio.value?.slug
  return slug ? localePath(`/p/${slug}`) : null
})
const publicUrl = computed(() =>
  publicPath.value ? new URL(publicPath.value, requestUrl.origin).href : null,
)
const pageOpen = computed(() => portfolio.value?.is_public === true && publicPath.value !== null)

const copyFeedback = computed(() => {
  if (copyState.value === 'copied') return t('portfolio.share.copied')
  if (copyState.value === 'failed') return t('portfolio.share.copyError')
  return ''
})

let loads = 0

/** A quiet reload keeps the list on screen and only shows the error state when there is none. */
async function load({ quiet = false } = {}): Promise<void> {
  loads += 1
  const ticket = loads
  if (!quiet) state.value = 'loading'
  try {
    const next = await api.request<Portfolio>('/portfolio')
    if (ticket !== loads) return
    portfolio.value = next
    state.value = 'ready'
  } catch (error) {
    if (ticket !== loads) return
    console.warn('[portfolio] could not load the portfolio', error)
    if (!quiet || portfolio.value === null) state.value = 'error'
  }
}

function replace(saved: PortfolioCase): void {
  const current = portfolio.value
  if (!current) return
  portfolio.value = {
    ...current,
    // Publishing a case also opens the page itself (backend `PortfolioService.set_visibility`).
    is_public: current.is_public || saved.is_public,
    cases: current.cases.map((item) => (item.id === saved.id ? saved : item)),
  }
  if (saved.is_public && current.slug === null) void load({ quiet: true })
}

async function copyLink(): Promise<void> {
  const url = publicUrl.value
  if (!url) return
  try {
    await navigator.clipboard.writeText(url)
    copyState.value = 'copied'
  } catch {
    copyState.value = 'failed'
  }
}

watch(publicUrl, () => {
  copyState.value = 'idle'
})

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="portfolio">
    <header class="portfolio__head">
      <h1 class="portfolio__title">{{ t('portfolio.title') }}</h1>
      <p class="portfolio__lead">{{ t('portfolio.lead') }}</p>
    </header>

    <p v-if="state === 'loading'" class="portfolio__status" role="status">
      {{ t('portfolio.loading') }}
    </p>

    <section v-else-if="state === 'error'" class="portfolio__problem" role="alert">
      <p>{{ t('portfolio.loadError') }}</p>
      <button type="button" class="button button--quiet portfolio__retry" @click="load()">
        {{ t('portfolio.retry') }}
      </button>
    </section>

    <section v-else-if="cases.length === 0" class="portfolio__empty" :aria-labelledby="emptyId">
      <div class="portfolio__folder" aria-hidden="true">
        <span class="portfolio__folder-tab" />
        <span class="portfolio__folder-sheet" />
      </div>
      <div class="portfolio__empty-copy">
        <h2 :id="emptyId" class="portfolio__empty-title">{{ t('portfolio.empty.title') }}</h2>
        <p class="portfolio__empty-body">{{ t('portfolio.empty.body') }}</p>
        <NuxtLinkLocale to="/feed" class="button button--primary">
          {{ t('portfolio.empty.cta') }}
        </NuxtLinkLocale>
      </div>
    </section>

    <template v-else>
      <section class="share" :class="{ 'share--open': pageOpen }" :aria-labelledby="shareId">
        <h2 :id="shareId" class="share__title">{{ t('portfolio.share.title') }}</h2>
        <template v-if="pageOpen && publicPath && publicUrl">
          <p class="share__lead">{{ t('portfolio.share.live') }}</p>
          <div class="share__address">
            <NuxtLink :to="publicPath" class="share__link">{{ publicUrl }}</NuxtLink>
            <button type="button" class="button button--quiet share__copy" @click="copyLink">
              {{ t('portfolio.share.copy') }}
            </button>
          </div>
          <p class="share__count">
            {{
              published > 0
                ? t('portfolio.share.count', { count: published, total: cases.length })
                : t('portfolio.share.none')
            }}
          </p>
          <p
            class="share__feedback"
            :class="{ 'share__feedback--failed': copyState === 'failed' }"
            role="status"
          >
            {{ copyFeedback }}
          </p>
        </template>
        <p v-else class="share__lead">{{ t('portfolio.share.off') }}</p>
      </section>

      <section class="portfolio__cases" :aria-labelledby="casesId">
        <h2 :id="casesId" class="portfolio__cases-title">{{ t('portfolio.cases') }}</h2>
        <CaseCard
          v-for="item in cases"
          :key="item.id"
          :item="item"
          owner
          @updated="replace"
          @stale="load({ quiet: true })"
        />
      </section>
    </template>
  </div>
</template>

<style scoped>
.portfolio {
  display: grid;
  gap: var(--space-6);
}

.portfolio__head {
  display: grid;
  gap: var(--space-2);
}

.portfolio__title {
  font-size: clamp(var(--fs-36), 5vw, var(--fs-48));
  line-height: 1;
}

.portfolio__lead {
  max-width: 56ch;
  color: var(--ink-soft);
}

.portfolio__status {
  color: var(--ink-soft);
}

.portfolio__problem {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  max-width: 44rem;
  padding: var(--space-5);
  border: 1px solid var(--rule);
  border-left: 4px solid var(--hard);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.portfolio__empty {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  gap: var(--space-6);
  padding: var(--space-7) var(--space-5);
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

/* An empty case folder: a tab and one ruled sheet with nothing filed on it yet. */
.portfolio__folder {
  position: relative;
  width: 112px;
  height: 96px;
}

.portfolio__folder-tab {
  position: absolute;
  top: 0;
  left: 0;
  width: 44px;
  height: 14px;
  border: 1px solid color-mix(in srgb, var(--carbon) 35%, transparent);
  border-bottom: 0;
  border-radius: var(--radius-chip) var(--radius-chip) 0 0;
  background: var(--carbon-wash);
}

.portfolio__folder-sheet {
  position: absolute;
  inset: 13px 0 0;
  border: 1px solid color-mix(in srgb, var(--carbon) 35%, transparent);
  border-radius: 0 var(--radius-sheet) var(--radius-sheet) var(--radius-sheet);
  background:
    repeating-linear-gradient(to bottom, transparent 0 17px, var(--rule) 17px 18px) 12px 22px /
      calc(100% - 24px) calc(100% - 30px) no-repeat,
    var(--carbon-wash);
}

.portfolio__empty-copy {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  max-width: 52ch;
}

.portfolio__empty-title {
  font-size: var(--fs-24);
  line-height: 1.1;
}

.portfolio__empty-body {
  color: var(--ink-soft);
}

.share {
  display: grid;
  gap: var(--space-2);
  max-width: 52rem;
  padding: var(--space-4) var(--space-5);
  border: 1px solid var(--rule);
  border-left: 4px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

/* An open page is the user's own published work, so it carries the carbon edge. */
.share--open {
  border-left-color: var(--carbon);
}

.share__title {
  font-size: var(--fs-21);
}

.share__lead {
  max-width: 60ch;
  color: var(--ink-soft);
}

.share__address {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-4);
  margin-top: var(--space-1);
}

.share__link {
  min-width: 0;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.share__copy {
  min-height: 40px;
  padding-block: var(--space-2);
  font-size: var(--fs-14);
}

.share__count {
  font-size: var(--fs-14);
}

.share__feedback {
  min-height: 1.5em;
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.share__feedback--failed {
  color: var(--hard);
}

.portfolio__cases {
  display: grid;
  gap: var(--space-5);
}

.portfolio__cases-title {
  font-size: var(--fs-24);
}

@media (max-width: 36rem) {
  .portfolio__empty {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-5);
    padding: var(--space-6) var(--space-4);
  }

  .share {
    padding-inline: var(--space-4);
  }
}
</style>
