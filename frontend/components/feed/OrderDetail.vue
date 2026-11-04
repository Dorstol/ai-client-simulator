<script setup lang="ts">
import { useApiClient } from '~/composables/useApi'
import { useFeedItemText } from '~/composables/useFeedItemText'
import { applyErrorKind, type ApplyErrorKind, type FeedItem } from '~/utils/feed'

const props = defineProps<{ item: FeedItem; now: number }>()

const emit = defineEmits<{
  /** `stale` means the item left the user's feed (taken or withdrawn), so the list should reload. */
  close: [result: { stale: boolean }]
  applied: [orderId: string]
}>()

interface QuotaStatus {
  limit: number
  used: number
}

const { t } = useI18n()
const api = useApiClient()
const titleId = useId()
const dialog = ref<HTMLDialogElement | null>(null)
const simHint = computed(() => t('sim.hint'))
const text = useFeedItemText(
  () => props.item,
  () => props.now,
)

const pending = ref(false)
const failure = ref<ApplyErrorKind | null>(null)
const quota = ref<QuotaStatus | null>(null)
let stale = false
let closed = false

onMounted(() => {
  if (dialog.value && !dialog.value.open) dialog.value.showModal()
})

function finish(): void {
  if (closed) return
  closed = true
  emit('close', { stale })
}

function requestClose(): void {
  if (dialog.value?.open) dialog.value.close()
  finish()
}

// A click that lands on the dialog element itself is a click on its backdrop.
function onDialogClick(event: MouseEvent): void {
  if (event.target === dialog.value) requestClose()
}

async function apply(): Promise<void> {
  pending.value = true
  failure.value = null
  try {
    const order = await api.request<{ id: string }>('/orders', {
      method: 'POST',
      body: { library_order_id: props.item.library_order_id },
    })
    emit('applied', order.id)
  } catch (error) {
    const kind = applyErrorKind(error)
    if (kind === 'alreadyTaken' || kind === 'unavailable') stale = true
    quota.value =
      kind === 'quotaExceeded'
        ? await api.request<QuotaStatus>('/subscription').catch(() => null)
        : null
    failure.value = kind
    pending.value = false
  }
}
</script>

<template>
  <dialog
    ref="dialog"
    class="order-detail"
    :aria-labelledby="titleId"
    @close="finish"
    @click="onDialogClick"
  >
    <div class="order-detail__sheet">
      <span
        class="order-detail__stripe"
        :class="`order-detail__stripe--${text.difficulty.value}`"
        aria-hidden="true"
      />

      <header class="order-detail__head">
        <span
          class="order-detail__difficulty"
          :class="`order-detail__difficulty--${text.difficulty.value}`"
        >
          {{ t(`feed.difficulty.${text.difficulty.value}`) }}
        </span>
        <button
          type="button"
          class="order-detail__close"
          :aria-label="t('feed.detail.close')"
          @click="requestClose"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M6 6l12 12M18 6 6 18" />
          </svg>
        </button>
      </header>

      <div class="order-detail__body">
        <h2 :id="titleId" class="order-detail__title">{{ item.title }}</h2>
        <p class="order-detail__brief">{{ item.brief }}</p>
        <ul class="order-detail__chips" :aria-label="t('feed.row.stacks')">
          <li v-for="stack in item.stacks" :key="stack" class="order-detail__chip">{{ stack }}</li>
        </ul>

        <section class="order-detail__terms" :aria-label="t('feed.detail.terms')">
          <dl>
            <div>
              <dt>{{ t('feed.detail.budget') }}</dt>
              <dd class="figures">{{ text.budget.value }}</dd>
            </div>
            <div>
              <dt>{{ t('feed.detail.deadline') }}</dt>
              <dd class="figures">{{ text.deadline.value }}</dd>
            </div>
          </dl>
          <p class="order-detail__note">{{ t('feed.detail.clockNote') }}</p>
        </section>

        <section class="order-detail__market" :aria-label="t('feed.row.market')">
          <SimTag class="order-detail__simtag" aria-hidden="true" />
          <ul class="order-detail__signals">
            <li>
              <span class="sim-value figures" :title="simHint">{{ text.responses.value }}</span>
            </li>
            <li>
              <span class="sim-value figures" :title="simHint">{{ text.lowestBid.value }}</span>
            </li>
            <li v-if="text.online.value">
              <span class="order-detail__dot" aria-hidden="true" />
              <span class="sim-value" :title="simHint">{{ text.online.value }}</span>
            </li>
            <li v-if="text.viewing.value">
              <span class="sim-value" :title="simHint">{{ text.viewing.value }}</span>
            </li>
            <li v-if="text.waiting.value">
              <span class="sim-value" :title="simHint">{{ text.waiting.value }}</span>
            </li>
            <li class="order-detail__posted">
              <span class="sim-value" :title="simHint">{{ text.posted.value }}</span>
            </li>
          </ul>
        </section>

        <p class="order-detail__note">{{ t('feed.detail.briefNote') }}</p>
      </div>

      <footer class="order-detail__actions">
        <p v-if="failure" class="order-detail__error" role="alert">
          <template v-if="failure === 'quotaExceeded' && quota">
            {{ t('feed.apply.errors.quotaExceededLimit', { used: quota.used, limit: quota.limit }) }}
          </template>
          <template v-else>{{ t(`feed.apply.errors.${failure}`) }}</template>
          <NuxtLinkLocale v-if="failure === 'profileRequired'" to="/profile">
            {{ t('feed.apply.errors.profileLink') }}
          </NuxtLinkLocale>
        </p>
        <button
          type="button"
          class="button button--primary order-detail__apply"
          :disabled="pending"
          :aria-busy="pending"
          @click="apply"
        >
          {{ pending ? t('feed.apply.pending') : t('feed.apply.cta') }}
        </button>
      </footer>
    </div>
  </dialog>
</template>

<style scoped>
.order-detail {
  width: min(34rem, 100%);
  max-width: 100%;
  height: 100%;
  max-height: 100%;
  margin: 0 0 0 auto;
  padding: 0;
  border: 0;
  border-left: 1px solid var(--rule);
  background: var(--sheet);
  color: var(--ink);
  overflow: hidden;
}

.order-detail[open] {
  animation: slide-in var(--dur-base) var(--ease-out);
}

.order-detail::backdrop {
  background: rgb(12 17 48 / 0.45);
}

:global(html:has(.order-detail[open])) {
  overflow: hidden;
}

.order-detail__sheet {
  display: grid;
  grid-template-rows: auto auto minmax(0, 1fr) auto;
  height: 100%;
}

.order-detail__stripe {
  height: var(--stripe-width);
  background: var(--rule);
}

.order-detail__stripe--easy {
  background: var(--easy);
}

.order-detail__stripe--medium {
  background: var(--medium);
}

.order-detail__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-3) 0 var(--space-5);
}

.order-detail__difficulty {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-14);
  font-weight: 600;
}

.order-detail__difficulty::before {
  content: '';
  width: 8px;
  height: 8px;
  border-radius: 2px;
  background: var(--rule);
}

.order-detail__difficulty--easy::before {
  background: var(--easy);
}

.order-detail__difficulty--medium::before {
  background: var(--medium);
}

.order-detail__close {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border: 0;
  border-radius: var(--radius-control);
  background: none;
  color: var(--ink-soft);
  cursor: pointer;
}

.order-detail__close:hover {
  background: var(--carbon-wash);
  color: var(--ink);
}

.order-detail__close svg {
  width: 20px;
  height: 20px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
}

.order-detail__body {
  display: grid;
  align-content: start;
  gap: var(--space-5);
  padding: var(--space-2) var(--space-5) var(--space-6);
  overflow-y: auto;
  overscroll-behavior: contain;
}

.order-detail__title {
  font-size: clamp(var(--fs-24), 5vw, var(--fs-36));
  line-height: 1.05;
}

.order-detail__brief {
  max-width: 60ch;
  font-size: var(--fs-18);
  line-height: 1.5;
  white-space: pre-line;
}

.order-detail__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.order-detail__chip {
  padding: 2px var(--space-2);
  border-radius: var(--radius-chip);
  background: var(--carbon-wash);
  color: var(--carbon);
  font-size: 0.78125rem;
  font-weight: 500;
}

.order-detail__terms {
  display: grid;
  gap: var(--space-2);
  padding-top: var(--space-4);
  border-top: 1px solid var(--rule);
}

.order-detail__terms dl {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
  margin: 0;
}

.order-detail__terms dt {
  color: var(--ink-soft);
  font-size: var(--fs-12);
}

.order-detail__terms dd {
  margin: 0;
  font-size: var(--fs-36);
  line-height: 1.05;
}

.order-detail__note {
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.order-detail__market {
  position: relative;
  padding: var(--space-5) var(--space-4) var(--space-4);
  border: var(--sim-dash);
  border-radius: var(--radius-sheet);
  background: var(--sim-wash);
}

.order-detail__simtag {
  position: absolute;
  top: -11px;
  right: var(--space-3);
}

.order-detail__signals {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: var(--fs-14);
}

.order-detail__signals li {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.order-detail__signals .figures {
  font-size: var(--fs-21);
}

.order-detail__posted {
  flex-basis: 100%;
  color: var(--ink-soft);
}

.order-detail__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--live);
}

.order-detail__actions {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
  border-top: 1px solid var(--rule);
  background: var(--sheet);
}

.order-detail__apply {
  width: 100%;
}

.order-detail__error {
  color: var(--hard);
  font-size: var(--fs-14);
  font-weight: 500;
}

.order-detail__error a {
  margin-left: var(--space-1);
  font-weight: 600;
}

@keyframes slide-in {
  from {
    transform: translateX(32px);
    opacity: 0;
  }
}

@media (max-width: 36rem) {
  .order-detail {
    width: 100%;
    border-left: 0;
  }

  .order-detail__terms dd {
    font-size: var(--fs-24);
  }
}
</style>
