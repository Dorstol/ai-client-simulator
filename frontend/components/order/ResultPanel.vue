<script setup lang="ts">
import { useApiClient } from '~/composables/useApi'
import { abortAfter } from '~/utils/abort'
import { ApiError } from '~/utils/api'
import { SCORE_MAX, SCORE_PARTS, type Order, type Review } from '~/utils/order'

const props = defineProps<{ order: Order }>()

const REQUEST_TIMEOUT_MS = 15_000

type ReviewState = 'idle' | 'loading' | 'ready' | 'missing' | 'error'

const { t } = useI18n()
const api = useApiClient()
const simHint = computed(() => t('sim.hint'))
const titleId = useId()

const review = ref<Review | null>(null)
const state = ref<ReviewState>('idle')

// A failed order has a review only when it failed at grading (stack mismatch); asking is cheap.
const hasReview = computed(() => props.order.status === 'reviewed' || props.order.status === 'failed')
const reviewing = computed(
  () =>
    props.order.status === 'delivered' ||
    (props.order.status === 'reviewed' && state.value === 'missing'),
)

const title = computed(() => {
  if (reviewing.value) return t('order.result.reviewingTitle')
  if (props.order.status === 'failed') return t('order.result.failedTitle')
  if (props.order.status === 'expired') return t('order.result.expiredTitle')
  return t('order.result.reviewedTitle')
})

const reason = computed(() => {
  if (reviewing.value) return t('order.result.reviewing')
  if (props.order.status === 'expired') return t('order.result.fail.expired')
  if (props.order.status !== 'failed') return null
  const why = review.value?.fail_reason ?? props.order.fail_reason
  return t(`order.result.fail.${why ?? 'unknown'}`)
})

const parts = computed(() => {
  const shown = review.value
  if (!shown) return []
  return SCORE_PARTS.map((part) => ({
    key: part.key,
    score: shown[part.key],
    max: part.max,
    share: `${Math.min(100, Math.max(0, (shown[part.key] / part.max) * 100))}%`,
  }))
})

let controller: AbortController | null = null

async function load(): Promise<void> {
  controller?.abort()
  controller = null
  if (!hasReview.value) {
    review.value = null
    state.value = 'idle'
    return
  }
  const current = new AbortController()
  controller = current
  const cancelTimeout = abortAfter(current, REQUEST_TIMEOUT_MS)
  state.value = 'loading'
  try {
    review.value = await api.request<Review>(
      `/orders/${encodeURIComponent(props.order.id)}/review`,
      { signal: current.signal },
    )
    state.value = 'ready'
  } catch (error) {
    if (controller !== current) return
    if (error instanceof ApiError && error.code === 'REVIEW_NOT_FOUND') {
      review.value = null
      state.value = 'missing'
    } else {
      console.warn('[order] could not load the review', error)
      state.value = 'error'
    }
  } finally {
    cancelTimeout()
  }
}

watch(
  () => `${props.order.id}:${props.order.status}`,
  () => void load(),
)

onMounted(() => {
  void load()
})

onBeforeUnmount(() => {
  controller?.abort()
})
</script>

<template>
  <section
    class="result"
    :class="`result--${reviewing ? 'reviewing' : order.status}`"
    :aria-labelledby="titleId"
  >
    <h2 :id="titleId" class="result__title">{{ title }}</h2>
    <p v-if="reason" class="result__reason">{{ reason }}</p>

    <p v-if="state === 'loading'" class="result__status" role="status">
      {{ t('order.result.loading') }}
    </p>

    <div v-if="state === 'error' || (reviewing && state === 'missing')" class="result__problem">
      <p v-if="state === 'error'" role="alert">{{ t('order.result.loadError') }}</p>
      <button type="button" class="button button--quiet result__retry" @click="load">
        {{ t('order.result.retry') }}
      </button>
    </div>

    <template v-if="review && state === 'ready'">
      <div class="result__score">
        <p class="result__score-label">{{ t('order.result.score') }}</p>
        <p class="result__total figures">
          {{ t('order.result.points', { score: review.total, max: SCORE_MAX }) }}
        </p>
      </div>

      <dl class="result__parts">
        <div v-for="part in parts" :key="part.key" class="result__part">
          <dt class="result__part-label">{{ t(`order.result.parts.${part.key}`) }}</dt>
          <dd class="result__part-value">
            <span class="figures">
              {{ t('order.result.points', { score: part.score, max: part.max }) }}
            </span>
            <span class="result__bar" aria-hidden="true">
              <span class="result__bar-fill" :style="{ width: part.share }" />
            </span>
          </dd>
        </div>
      </dl>

      <section v-if="review.strengths.length > 0" class="result__list result__strengths">
        <h3>{{ t('order.result.strengths') }}</h3>
        <ul>
          <li v-for="(item, index) in review.strengths" :key="index">{{ item }}</li>
        </ul>
      </section>

      <section v-if="review.gaps.length > 0" class="result__list result__gaps">
        <h3>{{ t('order.result.gaps') }}</h3>
        <ul>
          <li v-for="(item, index) in review.gaps" :key="index">{{ item }}</li>
        </ul>
      </section>

      <section class="result__review" :aria-label="t('order.result.review')">
        <header class="result__review-head">
          <h3>{{ t('order.result.review') }}</h3>
          <SimTag />
        </header>
        <blockquote class="result__quote">{{ review.review_text }}</blockquote>
        <p class="result__signature">
          <span class="sim-value" :title="simHint">
            {{ t('order.result.signature', { name: order.client_name }) }}
          </span>
        </p>
      </section>

      <!-- Only a reviewed order becomes a portfolio case (backend `create_from_review`). -->
      <NuxtLinkLocale
        v-if="order.status === 'reviewed'"
        to="/portfolio"
        class="button button--quiet result__portfolio"
      >
        {{ t('order.result.portfolioLink') }}
      </NuxtLinkLocale>
    </template>
  </section>
</template>

<style scoped>
.result {
  display: grid;
  gap: var(--space-4);
  padding: var(--space-4) var(--space-5) var(--space-5);
  border: 1px solid var(--rule);
  border-top: 4px solid var(--carbon);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.result--reviewing {
  border-top-color: var(--rule);
}

.result--failed,
.result--expired {
  border-top-color: var(--hard);
}

.result__title {
  font-size: var(--fs-24);
}

.result__reason {
  max-width: 60ch;
}

.result--failed .result__reason,
.result--expired .result__reason {
  color: var(--hard);
  font-weight: 500;
}

.result__status {
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.result__problem {
  display: grid;
  justify-items: start;
  gap: var(--space-2);
  color: var(--hard);
  font-size: var(--fs-14);
}

.result__score {
  display: grid;
  gap: var(--space-1);
  padding-top: var(--space-3);
  border-top: 1px solid var(--rule);
}

.result__score-label {
  color: var(--ink-soft);
  font-size: var(--fs-12);
}

.result__total {
  color: var(--carbon);
  font-size: var(--fs-48);
  line-height: 1;
}

.result--failed .result__total {
  color: var(--hard);
}

.result__parts {
  display: grid;
  gap: var(--space-3);
  margin: 0;
}

.result__part {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--space-1) var(--space-3);
  align-items: baseline;
  font-size: var(--fs-14);
}

/* The bar spans the row under the label and the figure. */
.result__part-value {
  display: contents;
}

.result__part-value .figures {
  grid-column: 2;
  grid-row: 1;
  font-size: var(--fs-18);
}

.result__bar {
  grid-column: 1 / -1;
  height: 6px;
  border-radius: 1px;
  background: var(--carbon-wash);
  overflow: hidden;
}

.result__bar-fill {
  display: block;
  height: 100%;
  background: var(--carbon);
}

.result__list {
  display: grid;
  gap: var(--space-2);
}

.result__list h3,
.result__review-head h3 {
  font-size: var(--fs-18);
}

.result__list ul {
  display: grid;
  gap: var(--space-1);
  margin: 0;
  padding-left: var(--space-5);
}

.result__review {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-4);
  border: var(--sim-dash);
  border-radius: var(--radius-sheet);
  background: var(--sim-wash);
}

.result__review-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}

.result__quote {
  margin: 0;
  white-space: pre-line;
  overflow-wrap: anywhere;
}

.result__signature {
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.result__portfolio {
  justify-self: start;
}
</style>
