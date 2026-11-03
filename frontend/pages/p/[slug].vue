<script setup lang="ts">
import CaseCard from '~/components/portfolio/CaseCard.vue'
import { useApiClient } from '~/composables/useApi'
import { loadPublicPortfolio } from '~/utils/portfolio'

type View = 'loading' | 'ready' | 'not-found' | 'error'

const { t } = useI18n()
const route = useRoute()
const api = useApiClient()
const casesId = useId()
const emptyId = useId()

const slug = computed(() => String(route.params.slug ?? ''))

// Fetched during server rendering, anonymously, so crawlers and link previews get the cases.
const { data, status, error, refresh } = await useAsyncData(
  () => `public-portfolio:${slug.value}`,
  () => loadPublicPortfolio(api, slug.value),
)

const portfolio = computed(() => (data.value?.kind === 'found' ? data.value.portfolio : null))
const count = computed(() => portfolio.value?.cases.length ?? 0)

const view = computed<View>(() => {
  if (data.value?.kind === 'found') return 'ready'
  if (data.value?.kind === 'not-found') return 'not-found'
  if (status.value === 'pending') return 'loading'
  return error.value ? 'error' : 'loading'
})

if (import.meta.server) {
  const event = useRequestEvent()
  if (event && view.value === 'not-found') setResponseStatus(event, 404)
  if (event && view.value === 'error') setResponseStatus(event, 503)
}

watch(
  error,
  (failure) => {
    if (failure) console.warn('[portfolio] could not load the public portfolio', failure)
  },
  { immediate: true },
)

const pageTitle = computed(() => {
  if (view.value === 'not-found') return t('publicPortfolio.notFound.title')
  if (view.value === 'error') return t('publicPortfolio.error.title')
  return t('publicPortfolio.metaTitle')
})

const description = computed(() =>
  count.value > 0
    ? t('publicPortfolio.metaDescription', { count: count.value }, count.value)
    : t('publicPortfolio.metaDescriptionEmpty'),
)

// hreflang alternates, x-default, canonical, og:url and og:locale come from the layout's
// useLocaleHead; this page adds what is specific to it.
useHead(() => ({ title: pageTitle.value }))
useSeoMeta({
  description: () => description.value,
  ogTitle: () => pageTitle.value,
  ogDescription: () => description.value,
  ogType: 'profile',
  ogSiteName: () => t('brand.name'),
  twitterCard: 'summary',
  // An open page with nothing published (every case hidden again) is thin content: keep it out.
  robots: () => (view.value === 'ready' && count.value > 0 ? 'index, follow' : 'noindex'),
})
</script>

<template>
  <div class="public">
    <p v-if="view === 'loading'" class="public__status" role="status">
      {{ t('publicPortfolio.loading') }}
    </p>

    <section v-else-if="view === 'not-found'" class="public__problem">
      <h1 class="public__problem-title">{{ t('publicPortfolio.notFound.title') }}</h1>
      <p>{{ t('publicPortfolio.notFound.body') }}</p>
      <NuxtLinkLocale to="/" class="button button--primary">
        {{ t('publicPortfolio.notFound.cta') }}
      </NuxtLinkLocale>
    </section>

    <section v-else-if="view === 'error'" class="public__problem" role="alert">
      <h1 class="public__problem-title">{{ t('publicPortfolio.error.title') }}</h1>
      <p>{{ t('publicPortfolio.error.body') }}</p>
      <button type="button" class="button button--quiet public__retry" @click="refresh()">
        {{ t('publicPortfolio.error.retry') }}
      </button>
    </section>

    <template v-else-if="portfolio">
      <header class="public__head">
        <h1 class="public__title">{{ t('publicPortfolio.title') }}</h1>
        <p class="public__lead">{{ t('publicPortfolio.lead') }}</p>
      </header>

      <div class="public__sim">
        <SimTag />
        <p class="public__notice">{{ t('publicPortfolio.notice') }}</p>
      </div>

      <section v-if="count > 0" class="public__cases" :aria-labelledby="casesId">
        <h2 :id="casesId" class="public__count">
          {{ t('publicPortfolio.count', { count }, count) }}
        </h2>
        <CaseCard
          v-for="(item, index) in portfolio.cases"
          :key="`${index}:${item.created_at}`"
          :item="item"
        />
      </section>

      <section v-else class="public__empty" :aria-labelledby="emptyId">
        <h2 :id="emptyId" class="public__empty-title">{{ t('publicPortfolio.empty.title') }}</h2>
        <p>{{ t('publicPortfolio.empty.body') }}</p>
      </section>

      <footer class="public__invite">
        <p>{{ t('publicPortfolio.invite.body') }}</p>
        <NuxtLinkLocale to="/" class="button button--quiet">
          {{ t('publicPortfolio.invite.cta') }}
        </NuxtLinkLocale>
      </footer>
    </template>
  </div>
</template>

<style scoped>
.public {
  display: grid;
  gap: var(--space-6);
}

.public__status {
  padding: var(--space-6) 0;
  color: var(--ink-soft);
}

.public__problem {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  max-width: 44rem;
  padding: var(--space-6) var(--space-5);
  border: 1px solid var(--rule);
  border-left: 4px solid var(--hard);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.public__problem-title {
  font-size: var(--fs-36);
  line-height: 1.05;
}

.public__head {
  display: grid;
  gap: var(--space-3);
}

.public__title {
  max-width: 20ch;
  font-size: clamp(var(--fs-48), 8vw, var(--fs-72));
  line-height: 0.95;
}

.public__lead {
  max-width: 60ch;
  color: var(--ink-soft);
  font-size: var(--fs-18);
}

/* The pink copy: the one statement every visitor must read before the cases. */
.public__sim {
  display: grid;
  justify-items: start;
  gap: var(--space-2);
  max-width: 52rem;
  padding: var(--space-4) var(--space-5);
  border: var(--sim-dash);
  border-radius: var(--radius-sheet);
  background: var(--sim-wash);
}

.public__notice {
  max-width: 60ch;
  font-size: var(--fs-18);
  font-weight: 500;
  line-height: 1.45;
}

.public__cases {
  display: grid;
  gap: var(--space-5);
}

.public__count {
  font-size: var(--fs-24);
}

.public__empty {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-6) var(--space-5);
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
  color: var(--ink-soft);
}

.public__empty-title {
  color: var(--ink);
  font-size: var(--fs-24);
}

.public__invite {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3) var(--space-5);
  padding-top: var(--space-5);
  border-top: 1px solid var(--rule);
  color: var(--ink-soft);
}
</style>
