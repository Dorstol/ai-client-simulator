<script setup lang="ts">
import { useApiClient } from '~/composables/useApi'
import { formatMoney } from '~/utils/format'
import { SCORE_MAX, SCORE_PARTS } from '~/utils/order'
import {
  isOwnerCase,
  visibilityErrorKind,
  webUrl,
  type PortfolioCase,
  type PublicPortfolioCase,
  type VisibilityErrorKind,
} from '~/utils/portfolio'

const props = withDefaults(
  defineProps<{
    item: PortfolioCase | PublicPortfolioCase
    /** The owner's view: adds the visibility switch and the link to the order. */
    owner?: boolean
  }>(),
  { owner: false },
)

const emit = defineEmits<{
  /** The backend saved a new visibility; the parent owns the list and replaces the case. */
  updated: [item: PortfolioCase]
  /** The case is gone on the server; the parent should reload the list. */
  stale: []
}>()

const { t, localeProperties } = useI18n()
const language = computed(() => localeProperties.value.language ?? 'en-US')
const api = useApiClient()
const titleId = useId()
const reviewId = useId()
const switchId = useId()
const hintId = useId()

const ownCase = computed(() => (props.owner && isOwnerCase(props.item) ? props.item : null))

// The value being saved; the switch shows it at once and falls back to the case on failure.
const requested = ref<boolean | null>(null)
const failure = ref<VisibilityErrorKind | null>(null)
// A failure message stays until the next press of the switch or for this long, whichever is first.
const FAILURE_VISIBLE_MS = 8_000
let failureTimer: ReturnType<typeof setTimeout> | undefined

function showFailure(kind: VisibilityErrorKind | null): void {
  clearTimeout(failureTimer)
  failure.value = kind
  if (kind !== null) failureTimer = setTimeout(() => (failure.value = null), FAILURE_VISIBLE_MS)
}

onBeforeUnmount(() => clearTimeout(failureTimer))
const pending = computed(() => requested.value !== null)
const checked = computed(() => requested.value ?? ownCase.value?.is_public ?? false)

const visibilityHint = computed(() => {
  if (pending.value) return t('portfolio.case.saving')
  return checked.value ? t('portfolio.case.publicHint') : t('portfolio.case.privateHint')
})

const price = computed(() => {
  const cents = props.item.agreed_price_cents
  return cents === null ? null : formatMoney(cents, language.value)
})

const siteHref = computed(() => webUrl(props.item.url))

// UTC, so the server-rendered public page and the browser agree on the day.
const reviewedOn = computed(() =>
  new Intl.DateTimeFormat(language.value, { dateStyle: 'medium', timeZone: 'UTC' }).format(
    Date.parse(props.item.created_at),
  ),
)

const parts = computed(() =>
  SCORE_PARTS.map((part) => {
    const score = props.item[part.key]
    return {
      key: part.key,
      score,
      max: part.max,
      share: `${Math.min(100, Math.max(0, (score / part.max) * 100))}%`,
    }
  }),
)

async function toggle(): Promise<void> {
  const current = ownCase.value
  if (!current || pending.value) return
  const next = !current.is_public
  requested.value = next
  showFailure(null)
  try {
    const saved = await api.request<PortfolioCase>(
      `/portfolio/cases/${encodeURIComponent(current.id)}`,
      { method: 'PATCH', body: { is_public: next } },
    )
    emit('updated', saved)
  } catch (error) {
    const kind = visibilityErrorKind(error)
    if (kind === 'generic') console.warn('[portfolio] could not change case visibility', error)
    showFailure(kind)
    if (kind === 'notFound') emit('stale')
  } finally {
    requested.value = null
  }
}
</script>

<template>
  <article class="case" :class="{ 'case--owner': ownCase }" :aria-labelledby="titleId">
    <header class="case__head">
      <SimTag
        class="case__sim"
        :label="t('portfolio.case.simulated')"
        :hint="t('portfolio.case.simulatedHint')"
      />
      <h3 :id="titleId" class="case__title">{{ item.title }}</h3>
      <p class="case__summary">{{ item.brief_summary }}</p>
    </header>

    <div class="case__grade">
      <p class="case__grade-label">{{ t('portfolio.case.score') }}</p>
      <p class="case__total figures">
        {{ t('order.result.points', { score: item.total, max: SCORE_MAX }) }}
      </p>
      <dl class="case__parts">
        <div v-for="part in parts" :key="part.key" class="case__part">
          <dt>{{ t(`order.result.parts.${part.key}`) }}</dt>
          <dd>
            <span class="figures">
              {{ t('order.result.points', { score: part.score, max: part.max }) }}
            </span>
            <span class="case__bar" aria-hidden="true">
              <span class="case__bar-fill" :style="{ width: part.share }" />
            </span>
          </dd>
        </div>
      </dl>
    </div>

    <dl class="case__facts">
      <div v-if="price">
        <dt>{{ t('portfolio.case.price') }}</dt>
        <dd class="case__price figures">{{ price }}</dd>
      </div>
      <div class="case__site">
        <dt>{{ t('portfolio.case.site') }}</dt>
        <dd>
          <a v-if="siteHref" :href="siteHref" target="_blank" rel="noopener noreferrer nofollow">{{
            item.url
          }}</a>
          <template v-else>{{ item.url }}</template>
        </dd>
      </div>
      <div>
        <dt>{{ t('portfolio.case.reviewed') }}</dt>
        <dd><time :datetime="item.created_at">{{ reviewedOn }}</time></dd>
      </div>
    </dl>

    <section class="case__review" :aria-labelledby="reviewId">
      <h4 :id="reviewId" class="case__review-title">{{ t('portfolio.case.review') }}</h4>
      <blockquote class="case__quote">{{ item.review_text }}</blockquote>
    </section>

    <footer v-if="ownCase" class="case__owner">
      <div class="case__visibility">
        <button
          :id="switchId"
          type="button"
          role="switch"
          class="switch"
          :aria-checked="checked"
          :aria-describedby="hintId"
          :aria-busy="pending"
          :aria-disabled="pending ? 'true' : undefined"
          @click="toggle"
        >
          <span class="switch__thumb" aria-hidden="true" />
        </button>
        <label :for="switchId" class="case__visibility-label">
          {{ t('portfolio.case.visibility') }}
        </label>
        <p :id="hintId" class="case__visibility-hint">{{ visibilityHint }}</p>
        <p v-if="failure" class="case__error" role="alert">
          {{ t(`portfolio.case.error.${failure}`) }}
        </p>
      </div>
      <NuxtLinkLocale :to="`/orders/${ownCase.order_id}`" class="case__order">
        {{ t('portfolio.case.openOrder') }}
      </NuxtLinkLocale>
    </footer>
  </article>
</template>

<style scoped>
/* A filed case sheet: the brief on the left, the grade stamped in the right-hand column. */
.case {
  display: grid;
  grid-template-areas:
    'head'
    'grade'
    'facts'
    'review';
  gap: var(--space-5);
  padding: var(--space-5);
  border: 1px solid var(--rule);
  border-top: 3px solid var(--carbon);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

/* The owner row exists only in the owner view, so a public sheet ends at the review. */
.case--owner {
  grid-template-areas:
    'head'
    'grade'
    'facts'
    'review'
    'owner';
}

.case__head {
  grid-area: head;
  display: grid;
  justify-items: start;
  gap: var(--space-2);
  min-width: 0;
}

.case__title {
  max-width: 32ch;
  font-size: clamp(var(--fs-24), 3.4vw, var(--fs-36));
  line-height: 1.02;
  overflow-wrap: anywhere;
}

.case__summary {
  max-width: 64ch;
  color: var(--ink-soft);
  white-space: pre-line;
  overflow-wrap: anywhere;
}

.case__grade {
  grid-area: grade;
  display: grid;
  align-content: start;
  gap: var(--space-2);
}

.case__grade-label {
  color: var(--ink-soft);
  font-size: var(--fs-12);
}

.case__total {
  color: var(--carbon);
  font-size: var(--fs-36);
  line-height: 1;
}

.case__parts {
  display: grid;
  gap: var(--space-2);
  margin: var(--space-2) 0 0;
}

.case__part {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 2px var(--space-3);
  align-items: baseline;
  font-size: var(--fs-14);
}

.case__part dt {
  color: var(--ink-soft);
}

/* The bar spans the row under the label and the figure. */
.case__part dd {
  display: contents;
}

.case__part .figures {
  grid-column: 2;
  grid-row: 1;
  font-size: var(--fs-16);
}

.case__bar {
  grid-column: 1 / -1;
  height: 4px;
  border-radius: 1px;
  background: var(--carbon-wash);
  overflow: hidden;
}

.case__bar-fill {
  display: block;
  height: 100%;
  background: var(--carbon);
}

.case__facts {
  grid-area: facts;
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3) var(--space-6);
  margin: 0;
  padding-top: var(--space-4);
  border-top: 1px solid var(--rule);
}

.case__facts > div {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.case__facts dt {
  color: var(--ink-soft);
  font-size: var(--fs-12);
}

.case__facts dd {
  margin: 0;
  overflow-wrap: anywhere;
}

.case__price {
  font-size: var(--fs-21);
  line-height: 1.15;
}

.case__site {
  flex: 1 1 16rem;
}

.case__review {
  grid-area: review;
  display: grid;
  gap: var(--space-2);
  padding: var(--space-4);
  border: var(--sim-dash);
  border-radius: var(--radius-sheet);
  background: var(--sim-wash);
}

.case__review-title {
  font-family: var(--font-display);
  font-size: var(--fs-18);
  font-weight: 600;
  margin: 0;
}

.case__quote {
  max-width: 68ch;
  margin: 0;
  white-space: pre-line;
  overflow-wrap: anywhere;
}

.case__owner {
  grid-area: owner;
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3) var(--space-5);
  padding-top: var(--space-4);
  border-top: 1px solid var(--rule);
}

.case__visibility {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  gap: 2px var(--space-3);
}

.case__visibility-label {
  font-weight: 600;
  cursor: pointer;
}

.case__visibility-hint,
.case__error {
  grid-column: 2;
  font-size: var(--fs-14);
}

.case__visibility-hint {
  color: var(--ink-soft);
}

.case__error {
  max-width: 48ch;
  color: var(--hard);
  font-weight: 500;
}

.case__order {
  align-self: center;
  font-size: var(--fs-14);
  font-weight: 600;
}

/* A paper switch: a 6 px control radius like every other control, carbon once it is on. */
.switch {
  position: relative;
  flex: none;
  width: 46px;
  height: 28px;
  padding: 0;
  border: 1px solid var(--ink-soft);
  border-radius: var(--radius-control);
  background: var(--paper);
  cursor: pointer;
  transition:
    background-color var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out);
}

.switch__thumb {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 20px;
  height: 20px;
  border-radius: var(--radius-chip);
  background: var(--ink-soft);
  transition:
    transform var(--dur-base) var(--ease-out),
    background-color var(--dur-fast) var(--ease-out);
}

.switch[aria-checked='true'] {
  border-color: var(--carbon);
  background: var(--carbon);
}

.switch[aria-checked='true'] .switch__thumb {
  background: var(--on-carbon);
  transform: translateX(18px);
}

/* aria-disabled, not disabled: the switch keeps keyboard focus while it saves. */
.switch[aria-disabled='true'] {
  cursor: progress;
  opacity: 0.72;
}

@media (min-width: 48rem) {
  .case {
    grid-template-columns: minmax(0, 1fr) 15rem;
    grid-template-areas:
      'head grade'
      'facts grade'
      'review review';
    column-gap: var(--space-6);
    padding: var(--space-5) var(--space-6) var(--space-6);
  }

  .case--owner {
    grid-template-areas:
      'head grade'
      'facts grade'
      'review review'
      'owner owner';
  }

  .case__grade {
    padding-left: var(--space-5);
    border-left: 1px solid var(--rule);
  }
}
</style>
