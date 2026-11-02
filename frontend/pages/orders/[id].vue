<script setup lang="ts">
import ChatPanel from '~/components/order/ChatPanel.vue'
import ContractCard from '~/components/order/ContractCard.vue'
import Countdown from '~/components/order/Countdown.vue'
import DeliverForm from '~/components/order/DeliverForm.vue'
import ResultPanel from '~/components/order/ResultPanel.vue'
import { useApiClient } from '~/composables/useApi'
import { usePolling } from '~/composables/usePolling'
import { ApiError } from '~/utils/api'
import {
  canDeliver,
  isFatalPollError,
  isTerminal,
  TRACK_STEPS,
  trackProgress,
  type Order,
} from '~/utils/order'

definePageMeta({ middleware: 'auth', key: (route) => route.path })

const ORDER_POLL_MS = 10_000
const MAX_BACKOFF_MS = 60_000
const REQUEST_TIMEOUT_MS = 15_000

type LoadState = 'loading' | 'ready' | 'not-found' | 'error'

const { t, localeProperties } = useI18n()
const language = computed(() => localeProperties.value.language ?? 'en-US')
const route = useRoute()
const api = useApiClient()
const simHint = computed(() => t('sim.hint'))
const briefId = useId()
const deliveryId = useId()

const orderId = String(route.params.id ?? '')
const state = ref<LoadState>('loading')
const order = ref<Order | null>(null)
// Bumped whenever a confirm or delivery answers, so a poll that started before it cannot
// overwrite the newer order with an older copy.
let localWrites = 0

useHead(() => ({ title: order.value?.title ?? t('order.metaTitle') }))

const progress = computed(() => (order.value ? trackProgress(order.value) : null))
const steps = computed(() => {
  const current = progress.value
  if (!current) return []
  const reached = TRACK_STEPS.map((step, index) => ({
    key: step,
    done: index < current.reached || (index === current.reached && current.outcome !== null),
    current: index === current.reached && current.outcome === null,
    outcome: false,
  }))
  if (current.outcome === null) return reached
  return [
    ...reached.slice(0, current.reached + 1),
    { key: current.outcome, done: false, current: true, outcome: true },
  ]
})

const showResult = computed(() => {
  const status = order.value?.status
  return status === 'delivered' || (status !== undefined && isTerminal(status))
})

const showCountdown = computed(
  () => order.value?.status === 'in_progress' && order.value.deadline_at !== null,
)

const deliveredAt = computed(() => {
  const at = order.value?.delivered_at
  if (!at) return null
  return new Intl.DateTimeFormat(language.value, { dateStyle: 'medium', timeStyle: 'short' }).format(
    Date.parse(at),
  )
})

const isWebLink = (url: string | null): url is string => url !== null && /^https?:\/\//i.test(url)

const isMissing = (error: unknown): boolean =>
  error instanceof ApiError && (error.status === 404 || error.status === 422)

async function fetchOrder(signal: AbortSignal): Promise<void> {
  const seen = localWrites
  const next = await api.request<Order>(`/orders/${encodeURIComponent(orderId)}`, { signal })
  if (seen !== localWrites) return
  order.value = next
  state.value = 'ready'
}

const poller = usePolling({
  run: fetchOrder,
  intervalMs: ORDER_POLL_MS,
  maxBackoffMs: MAX_BACKOFF_MS,
  timeoutMs: REQUEST_TIMEOUT_MS,
  isFatal: (error) => isMissing(error) || isFatalPollError(error),
  onError: (error, failures) => {
    if (isMissing(error)) {
      order.value = null
      state.value = 'not-found'
      return
    }
    if (state.value !== 'ready') state.value = 'error'
    if (failures === 1) console.warn('[order] could not load the order', error)
  },
})

function apply(next: Order): void {
  localWrites += 1
  order.value = next
}

function refresh(): void {
  poller.refresh()
}

function retry(): void {
  state.value = 'loading'
  poller.stop()
  poller.start()
}

watch(
  () => order.value?.status,
  (status) => {
    if (status !== undefined && isTerminal(status)) poller.stop()
  },
)

onMounted(() => {
  poller.start()
})
</script>

<template>
  <div class="room">
    <p v-if="state === 'loading'" class="room__status" role="status">{{ t('order.loading') }}</p>

    <section v-else-if="state === 'not-found'" class="room__problem">
      <h1 class="room__problem-title">{{ t('order.notFound.title') }}</h1>
      <p>{{ t('order.notFound.body') }}</p>
      <NuxtLinkLocale to="/feed" class="button button--primary">
        {{ t('order.notFound.cta') }}
      </NuxtLinkLocale>
    </section>

    <section v-else-if="state === 'error'" class="room__problem" role="alert">
      <h1 class="room__problem-title">{{ t('order.error.title') }}</h1>
      <p>{{ t('order.error.body') }}</p>
      <button type="button" class="button button--quiet room__retry" @click="retry">
        {{ t('order.error.retry') }}
      </button>
    </section>

    <template v-else-if="order">
      <header class="room__head">
        <NuxtLinkLocale to="/feed" class="room__back">
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3 5 8l5 5" /></svg>
          {{ t('order.back') }}
        </NuxtLinkLocale>
        <h1 class="room__title">{{ order.title }}</h1>
        <p class="room__client">
          <i18n-t keypath="order.client" tag="span" scope="global">
            <template #name>
              <span class="sim-value" :title="simHint">{{ order.client_name }}</span>
            </template>
          </i18n-t>
          <SimTag />
        </p>
        <ol class="track" :aria-label="t('order.track.label')">
          <li
            v-for="step in steps"
            :key="step.key"
            class="track__step"
            :class="{
              'track__step--done': step.done,
              'track__step--current': step.current,
              'track__step--outcome': step.outcome,
            }"
            :aria-current="step.current ? 'step' : undefined"
          >
            <span class="track__label">{{ t(`order.status.${step.key}`) }}</span>
          </li>
        </ol>
      </header>

      <div class="room__grid">
        <div class="room__main">
          <section class="room__brief" :aria-labelledby="briefId">
            <h2 :id="briefId" class="room__section-title">{{ t('order.brief') }}</h2>
            <p class="room__brief-text">{{ order.brief }}</p>
          </section>
          <ChatPanel
            :order-id="order.id"
            :status="order.status"
            :client-name="order.client_name"
            @activity="refresh"
          />
        </div>

        <aside class="room__side">
          <ResultPanel v-if="showResult" :order="order" />
          <Countdown v-if="showCountdown && order.deadline_at" :deadline-at="order.deadline_at" />
          <ContractCard :order="order" @confirmed="apply" @stale="refresh" />
          <DeliverForm
            v-if="canDeliver(order)"
            :order-id="order.id"
            @delivered="apply"
            @stale="refresh"
          />
          <section v-if="order.delivered_url" class="delivery" :aria-labelledby="deliveryId">
            <h2 :id="deliveryId" class="room__section-title">{{ t('order.delivery.title') }}</h2>
            <dl class="delivery__facts">
              <div>
                <dt>{{ t('order.delivery.site') }}</dt>
                <dd>
                  <a
                    v-if="isWebLink(order.delivered_url)"
                    :href="order.delivered_url"
                    target="_blank"
                    rel="noopener noreferrer nofollow"
                  >{{ order.delivered_url }}</a>
                  <template v-else>{{ order.delivered_url }}</template>
                </dd>
              </div>
              <div v-if="order.repo_url">
                <dt>{{ t('order.delivery.repo') }}</dt>
                <dd>
                  <a
                    v-if="isWebLink(order.repo_url)"
                    :href="order.repo_url"
                    target="_blank"
                    rel="noopener noreferrer nofollow"
                  >{{ order.repo_url }}</a>
                  <template v-else>{{ order.repo_url }}</template>
                </dd>
              </div>
              <div v-if="order.declared_stack && order.declared_stack.length > 0">
                <dt>{{ t('order.delivery.stack') }}</dt>
                <dd>
                  <ul class="delivery__chips">
                    <li v-for="stack in order.declared_stack" :key="stack">{{ stack }}</li>
                  </ul>
                </dd>
              </div>
              <div v-if="deliveredAt && order.delivered_at">
                <dt>{{ t('order.delivery.at') }}</dt>
                <dd><time :datetime="order.delivered_at">{{ deliveredAt }}</time></dd>
              </div>
            </dl>
          </section>
        </aside>
      </div>
    </template>
  </div>
</template>

<style scoped>
.room {
  display: grid;
  gap: var(--space-6);
}

.room__status {
  padding: var(--space-6) 0;
  color: var(--ink-soft);
}

.room__problem {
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

.room__problem-title {
  font-size: var(--fs-36);
  line-height: 1.05;
}

.room__head {
  display: grid;
  gap: var(--space-3);
}

.room__back {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  justify-self: start;
  font-size: var(--fs-14);
  font-weight: 600;
  text-decoration: none;
}

.room__back svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.room__back:hover {
  text-decoration: underline;
}

.room__title {
  max-width: 28ch;
  font-size: clamp(var(--fs-36), 6vw, var(--fs-60));
  line-height: 0.98;
}

.room__client {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-3);
  color: var(--ink-soft);
}

.track {
  display: flex;
  gap: var(--space-1);
  max-width: 52rem;
  margin: var(--space-2) 0 0;
  padding: 0;
  list-style: none;
}

.track__step {
  flex: 1 1 0;
  min-width: 0;
  padding-top: var(--space-2);
  border-top: 3px solid var(--rule);
  color: var(--ink-soft);
  font-size: var(--fs-12);
  font-weight: 600;
  line-height: 1.3;
}

.track__step--done {
  border-top-color: var(--carbon);
  color: var(--ink);
}

.track__step--current {
  border-top-color: var(--carbon);
  color: var(--carbon);
  font-size: var(--fs-14);
}

.track__step--outcome {
  border-top-color: var(--hard);
  color: var(--hard);
}

.room__grid {
  display: grid;
  gap: var(--space-5);
  align-items: start;
}

.room__main,
.room__side {
  display: grid;
  gap: var(--space-5);
  min-width: 0;
}

.room__section-title {
  font-size: var(--fs-24);
}

.room__brief {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-4) var(--space-5) var(--space-5);
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.room__brief-text {
  max-width: 68ch;
  font-size: var(--fs-18);
  line-height: 1.55;
  white-space: pre-line;
  overflow-wrap: anywhere;
}

.delivery {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5) var(--space-5);
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.delivery__facts {
  display: grid;
  gap: var(--space-3);
  margin: 0;
}

.delivery__facts dt {
  color: var(--ink-soft);
  font-size: var(--fs-12);
}

.delivery__facts dd {
  margin: 0;
  overflow-wrap: anywhere;
}

.delivery__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: var(--space-1) 0 0;
  padding: 0;
  list-style: none;
}

.delivery__chips li {
  padding: 2px var(--space-2);
  border-radius: var(--radius-chip);
  background: var(--carbon-wash);
  color: var(--carbon);
  font-size: 0.78125rem;
  font-weight: 500;
}

/* Phones: what needs doing now (result, clock, contract, delivery) comes before the chat. */
@media (max-width: 63.99rem) {
  .room__side {
    order: -1;
  }
}

@media (min-width: 64rem) {
  .room__grid {
    grid-template-columns: minmax(0, 1fr) 23rem;
  }
}

/* Phones: the other steps shrink to bars and the current one takes the room its label needs. */
@media (max-width: 40rem) {
  .track__step {
    min-width: 12px;
  }

  .track__step--current {
    flex: 0 1 auto;
    max-width: 60%;
  }

  .track__step:not(.track__step--current) .track__label {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }
}
</style>
