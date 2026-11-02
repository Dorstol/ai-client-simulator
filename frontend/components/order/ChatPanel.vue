<script setup lang="ts">
import { useApiClient } from '~/composables/useApi'
import { usePolling } from '~/composables/usePolling'
import { abortAfter } from '~/utils/abort'
import { ApiError } from '~/utils/api'
import {
  isChatOpen,
  isDelivered,
  isFatalPollError,
  isTerminal,
  MAX_MESSAGE_CHARS,
  mergeMessages,
  sendErrorKind,
  type ChatMessage,
  type OrderStatus,
  type SendErrorKind,
} from '~/utils/order'

const props = defineProps<{
  orderId: string
  status: OrderStatus
  clientName: string
}>()

const emit = defineEmits<{
  /** Something happened that can change the order: a new client message, or the user sent one. */
  activity: []
}>()

const POLL_INTERVAL_MS = 5_000
const MAX_BACKOFF_MS = 60_000
const REQUEST_TIMEOUT_MS = 15_000
// The backend delays a client reply by at most client_reply_max_delay_seconds (30 min by
// default); past that the reply is not coming soon, so "typing" would mislead.
const TYPING_WINDOW_MS = 30 * 60_000
const COUNTER_FROM = MAX_MESSAGE_CHARS - 500
const NEAR_BOTTOM_PX = 80

const { t, localeProperties } = useI18n()
const language = computed(() => localeProperties.value.language ?? 'en-US')
const api = useApiClient()
const simHint = computed(() => t('sim.hint'))
const titleId = useId()
const inputId = useId()
const hintId = useId()
const logElement = useTemplateRef<HTMLElement>('log')
const inputElement = useTemplateRef<HTMLTextAreaElement>('input')

const messages = ref<ChatMessage[]>([])
const loaded = ref(false)
const pollFailed = ref(false)
const now = ref(Date.now())
const draft = ref('')
const sending = ref(false)
const sendError = ref<SendErrorKind | null>(null)
const unseen = ref(false)

const path = computed(() => `/orders/${encodeURIComponent(props.orderId)}/messages`)
const open = computed(() => isChatOpen(props.status))
const visible = computed(() => messages.value.filter((item) => isDelivered(item, now.value)))

// The backend stores the client's reply with a human-like delay and hides it until then, so a
// last word from the user means a reply is on its way.
const typing = computed(() => {
  if (!open.value) return false
  const last = visible.value.at(-1)
  return last?.role === 'user' && now.value - Date.parse(last.deliver_at) < TYPING_WINDOW_MS
})

const hint = computed(() => {
  switch (props.status) {
    case 'applied':
    case 'negotiating':
    case 'agreed':
    case 'delivered':
      return t(`order.chat.hints.${props.status}`)
    case 'in_progress':
      return null
    default:
      return t('order.chat.hints.closed')
  }
})

const timeFormat = computed(() => new Intl.DateTimeFormat(language.value, { timeStyle: 'short' }))
const dateTimeFormat = computed(
  () => new Intl.DateTimeFormat(language.value, { dateStyle: 'medium', timeStyle: 'short' }),
)

function stamp(iso: string): string {
  const date = new Date(iso)
  const today = date.toDateString() === new Date(now.value).toDateString()
  return (today ? timeFormat : dateTimeFormat).value.format(date)
}

function absorb(incoming: readonly ChatMessage[]): void {
  const known = new Set(messages.value.map((item) => item.id))
  const fresh = incoming.filter((item) => !known.has(item.id))
  messages.value = mergeMessages(messages.value, incoming)
  if (loaded.value && fresh.some((item) => item.role !== 'user')) emit('activity')
}

async function load(signal: AbortSignal): Promise<void> {
  const list = await api.request<ChatMessage[]>(path.value, { signal })
  now.value = Date.now()
  absorb(list)
  loaded.value = true
  pollFailed.value = false
}

function onPollError(error: unknown, failures: number): void {
  if (error instanceof ApiError && error.status === 401) return
  pollFailed.value = true
  if (failures === 1) console.warn('[chat] could not load messages', error)
}

const poller = usePolling({
  run: load,
  intervalMs: POLL_INTERVAL_MS,
  maxBackoffMs: MAX_BACKOFF_MS,
  timeoutMs: REQUEST_TIMEOUT_MS,
  isFatal: isFatalPollError,
  onError: onPollError,
})

let finalLoad: AbortController | null = null

// A closed order changes no more, but a notice may have been posted along with the closing.
async function loadOnce(): Promise<void> {
  finalLoad?.abort()
  const controller = new AbortController()
  finalLoad = controller
  const cancelTimeout = abortAfter(controller, REQUEST_TIMEOUT_MS)
  try {
    await load(controller.signal)
  } catch (error) {
    if (finalLoad === controller) onPollError(error, 1)
  } finally {
    cancelTimeout()
  }
}

watch(
  () => props.status,
  (status, previous) => {
    if (isTerminal(status) === isTerminal(previous)) return
    if (isTerminal(status)) {
      poller.stop()
      void loadOnce()
    } else {
      poller.start()
    }
  },
)

function nearBottom(): boolean {
  const log = logElement.value
  if (!log) return true
  return log.scrollHeight - log.scrollTop - log.clientHeight <= NEAR_BOTTOM_PX
}

async function scrollToEnd(): Promise<void> {
  unseen.value = false
  await nextTick()
  const log = logElement.value
  if (log) log.scrollTop = log.scrollHeight
}

function onScroll(): void {
  if (nearBottom()) unseen.value = false
}

// Runs before the DOM update, so nearBottom() still measures the old list.
watch(
  () => visible.value.length,
  (length, previous) => {
    if (previous === 0 || nearBottom() || visible.value.at(-1)?.role === 'user') {
      void scrollToEnd()
    } else if (length > previous) {
      unseen.value = true
    }
  },
)

async function send(): Promise<void> {
  const text = draft.value.trim()
  if (sending.value || !open.value || text === '') return
  sending.value = true
  sendError.value = null
  try {
    const sent = await api.request<ChatMessage>(path.value, { method: 'POST', body: { text } })
    now.value = Date.now()
    absorb([sent])
    draft.value = ''
    emit('activity')
    void scrollToEnd()
  } catch (error) {
    const kind = sendErrorKind(error)
    sendError.value = kind
    if (kind === 'closed') emit('activity')
  } finally {
    sending.value = false
  }
  await nextTick()
  inputElement.value?.focus()
}

onMounted(() => {
  if (isTerminal(props.status)) void loadOnce()
  else poller.start()
})

onBeforeUnmount(() => {
  const pending = finalLoad
  finalLoad = null
  pending?.abort()
})
</script>

<template>
  <section class="chat" :aria-labelledby="titleId">
    <header class="chat__head">
      <h2 :id="titleId" class="chat__title">
        <i18n-t keypath="order.chat.title" scope="global">
          <template #name>
            <span class="sim-value" :title="simHint">{{ clientName }}</span>
          </template>
        </i18n-t>
      </h2>
      <SimTag />
    </header>

    <div class="chat__frame">
      <div
        ref="log"
        class="chat__log"
        role="log"
        tabindex="0"
        :aria-label="t('order.chat.log')"
        :aria-busy="!loaded"
        @scroll="onScroll"
      >
        <p v-if="!loaded && !pollFailed" class="chat__status">{{ t('order.chat.loading') }}</p>
        <p v-else-if="loaded && visible.length === 0" class="chat__status">
          {{ t('order.chat.empty') }}
        </p>
        <ol v-if="visible.length > 0" class="chat__messages">
          <li
            v-for="item in visible"
            :key="item.id"
            class="chat__message"
            :class="`chat__message--${item.role}`"
          >
            <p class="chat__author">
              <span v-if="item.role === 'client'" class="sim-value" :title="simHint">
                {{ clientName }}
              </span>
              <template v-else-if="item.role === 'user'">{{ t('order.chat.you') }}</template>
              <template v-else>{{ t('order.chat.system') }}</template>
            </p>
            <p class="chat__text">{{ item.content }}</p>
            <time class="chat__time" :datetime="item.deliver_at">{{ stamp(item.deliver_at) }}</time>
          </li>
        </ol>
        <p v-if="typing" class="chat__typing">
          {{ t('order.chat.typing', { name: clientName }) }}
        </p>
      </div>
      <button v-if="unseen" type="button" class="chat__jump" @click="scrollToEnd">
        {{ t('order.chat.newMessages') }}
      </button>
    </div>

    <p v-if="pollFailed" class="chat__poll-error" role="status">
      {{ loaded ? t('order.chat.refreshError') : t('order.chat.loadError') }}
    </p>

    <form class="chat__form" @submit.prevent="send">
      <p v-if="hint" :id="hintId" class="chat__hint">{{ hint }}</p>
      <label :for="inputId" class="visually-hidden">
        {{ t('order.chat.label', { name: clientName }) }}
      </label>
      <textarea
        :id="inputId"
        ref="input"
        v-model="draft"
        class="chat__input"
        rows="3"
        :maxlength="MAX_MESSAGE_CHARS"
        :disabled="!open || sending"
        :placeholder="t('order.chat.placeholder')"
        :aria-describedby="hint ? hintId : undefined"
        @keydown.enter.ctrl.prevent="send"
        @keydown.enter.meta.prevent="send"
      />
      <div class="chat__actions">
        <p v-if="sendError" class="chat__send-error" role="alert">
          {{ t(`order.chat.errors.${sendError}`, { max: MAX_MESSAGE_CHARS }) }}
        </p>
        <span v-if="draft.length >= COUNTER_FROM" class="chat__counter" aria-live="polite">
          {{ t('order.chat.counter', { count: draft.length, max: MAX_MESSAGE_CHARS }) }}
        </span>
        <button
          type="submit"
          class="button button--primary chat__send"
          :disabled="!open || sending || draft.trim() === ''"
          :aria-busy="sending"
        >
          {{ sending ? t('order.chat.sending') : t('order.chat.send') }}
        </button>
      </div>
    </form>
  </section>
</template>

<style scoped>
.chat {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  padding: var(--space-4) var(--space-5) var(--space-5);
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.chat__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2) var(--space-3);
}

.chat__title {
  font-size: var(--fs-24);
}

.chat__frame {
  position: relative;
}

.chat__log {
  display: grid;
  align-content: start;
  gap: var(--space-3);
  min-height: 16rem;
  max-height: min(60vh, 36rem);
  padding: var(--space-4) var(--space-3);
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--paper);
  overflow-y: auto;
  overscroll-behavior: contain;
}

.chat__log:focus-visible {
  outline-offset: -2px;
}

.chat__status {
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.chat__messages {
  display: grid;
  gap: var(--space-3);
  margin: 0;
  padding: 0;
  list-style: none;
}

.chat__message {
  display: grid;
  gap: 2px;
  max-width: min(36rem, 88%);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sheet);
}

/* The client is invented by the platform: dashed magenta, like every simulated thing. */
.chat__message--client {
  justify-self: start;
  border: var(--sim-dash);
  background: var(--sheet);
}

/* The user's own words are real work: carbon ink. */
.chat__message--user {
  justify-self: end;
  border: 1px solid color-mix(in srgb, var(--carbon) 35%, transparent);
  border-right: 3px solid var(--carbon);
  background: var(--carbon-wash);
}

.chat__message--system {
  justify-self: center;
  max-width: 100%;
  padding-block: var(--space-1);
  color: var(--ink-soft);
  text-align: center;
}

.chat__author {
  color: var(--ink-soft);
  font-size: var(--fs-12);
  font-weight: 600;
}

.chat__message--user .chat__author {
  color: var(--carbon);
}

.chat__text {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.chat__message--system .chat__text {
  font-size: var(--fs-14);
}

.chat__time {
  justify-self: end;
  color: var(--ink-soft);
  font-size: var(--fs-12);
  font-variant-numeric: tabular-nums;
}

.chat__message--system .chat__time {
  justify-self: center;
}

.chat__typing {
  justify-self: start;
  padding: var(--space-1) var(--space-3);
  border: var(--sim-dash);
  border-radius: var(--radius-sheet);
  color: var(--ink-soft);
  font-size: var(--fs-14);
  font-style: italic;
}

.chat__jump {
  position: absolute;
  bottom: var(--space-3);
  left: 50%;
  padding: var(--space-1) var(--space-3);
  border: 1px solid var(--carbon);
  border-radius: var(--radius-control);
  background: var(--sheet);
  color: var(--carbon);
  font-size: var(--fs-14);
  font-weight: 600;
  cursor: pointer;
  transform: translateX(-50%);
}

.chat__poll-error {
  color: var(--hard);
  font-size: var(--fs-14);
}

.chat__form {
  display: grid;
  gap: var(--space-2);
}

.chat__hint {
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.chat__input {
  width: 100%;
  min-height: 5.5rem;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--rule);
  border-radius: var(--radius-control);
  background: var(--paper);
  color: var(--ink);
  font: inherit;
  resize: vertical;
}

.chat__input:hover:not(:disabled) {
  border-color: var(--ink-soft);
}

.chat__input:focus-visible {
  border-color: var(--carbon);
  outline-offset: 0;
}

.chat__input:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.chat__input::placeholder {
  color: var(--ink-soft);
  opacity: 0.7;
}

.chat__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2) var(--space-4);
}

.chat__send-error {
  flex: 1 1 14rem;
  color: var(--hard);
  font-size: var(--fs-14);
  font-weight: 500;
}

.chat__counter {
  color: var(--ink-soft);
  font-size: var(--fs-12);
  font-variant-numeric: tabular-nums;
}

.chat__send {
  min-width: 8rem;
}

.chat__send:disabled:not([aria-busy='true']) {
  cursor: not-allowed;
}
</style>
