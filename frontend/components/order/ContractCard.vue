<script setup lang="ts">
import { useApiClient } from '~/composables/useApi'
import { formatMoney } from '~/utils/format'
import {
  canConfirm,
  confirmErrorKind,
  hasTerms,
  type ConfirmErrorKind,
  type Order,
  type OrderStatus,
} from '~/utils/order'

const props = defineProps<{ order: Order }>()

const emit = defineEmits<{
  confirmed: [order: Order]
  /** The order changed on the server; the page should reload it. */
  stale: []
}>()

const NEGOTIATION: readonly OrderStatus[] = ['applied', 'negotiating', 'agreed']

const { t, localeProperties } = useI18n()
const language = computed(() => localeProperties.value.language ?? 'en-US')
const api = useApiClient()
const titleId = useId()
const hintId = useId()

const pending = ref(false)
const failure = ref<ConfirmErrorKind | null>(null)

const terms = computed(() => hasTerms(props.order))
const signed = computed(() => props.order.deadline_at !== null)
const showConfirm = computed(() => !signed.value && NEGOTIATION.includes(props.order.status))
const stateKey = computed(() => (signed.value ? 'signed' : terms.value ? 'agreed' : 'draft'))

const price = computed(() => {
  const cents = props.order.agreed_price_cents
  return cents === null ? null : formatMoney(cents, language.value)
})

const days = computed(() => props.order.agreed_deadline_days)

const deadline = computed(() =>
  days.value === null ? null : t('order.contract.deadlineDays', { count: days.value }, days.value),
)

const dueDate = computed(() => {
  const at = props.order.deadline_at
  if (at === null) return ''
  return new Intl.DateTimeFormat(language.value, { dateStyle: 'medium', timeStyle: 'short' }).format(
    Date.parse(at),
  )
})

async function confirm(): Promise<void> {
  if (pending.value || !canConfirm(props.order)) return
  pending.value = true
  failure.value = null
  try {
    const updated = await api.request<Order>(
      `/orders/${encodeURIComponent(props.order.id)}/confirm`,
      { method: 'POST' },
    )
    emit('confirmed', updated)
  } catch (error) {
    const kind = confirmErrorKind(error)
    failure.value = kind
    if (kind === 'changed' || kind === 'notFound') emit('stale')
  } finally {
    pending.value = false
  }
}
</script>

<template>
  <section class="contract" :class="`contract--${stateKey}`" :aria-labelledby="titleId">
    <header class="contract__head">
      <h2 :id="titleId" class="contract__title">{{ t('order.contract.title') }}</h2>
      <span class="contract__state">{{ t(`order.contract.state.${stateKey}`) }}</span>
    </header>

    <dl class="contract__terms">
      <div>
        <dt>{{ t('order.contract.price') }}</dt>
        <dd :class="price ? 'figures contract__figure' : 'contract__pending'">
          {{ price ?? t('order.contract.pending') }}
        </dd>
      </div>
      <div>
        <dt>{{ t('order.contract.deadline') }}</dt>
        <dd :class="deadline ? 'figures contract__figure' : 'contract__pending'">
          {{ deadline ?? t('order.contract.pending') }}
        </dd>
      </div>
      <div class="contract__scope">
        <dt>{{ t('order.contract.scope') }}</dt>
        <dd :class="{ contract__pending: !order.agreed_scope }">
          {{ order.agreed_scope || t('order.contract.pending') }}
        </dd>
      </div>
    </dl>

    <template v-if="showConfirm">
      <p :id="hintId" class="contract__hint">
        {{
          terms && days !== null
            ? t('order.contract.confirmNote', { count: days }, days)
            : t('order.contract.noTerms')
        }}
      </p>
      <button
        type="button"
        class="button button--primary contract__confirm"
        :disabled="!canConfirm(order) || pending"
        :aria-busy="pending"
        :aria-describedby="hintId"
        @click="confirm"
      >
        {{ pending ? t('order.contract.confirming') : t('order.contract.confirm') }}
      </button>
    </template>
    <p v-else-if="signed" class="contract__signed">
      {{ t('order.contract.signed', { date: dueDate }) }}
    </p>

    <p v-if="failure" class="contract__error" role="alert">
      {{ t(`order.contract.errors.${failure}`) }}
    </p>
  </section>
</template>

<style scoped>
.contract {
  display: grid;
  gap: var(--space-4);
  padding: var(--space-4) var(--space-5) var(--space-5);
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.contract--agreed,
.contract--signed {
  box-shadow: inset 4px 0 0 var(--carbon);
}

.contract__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-3);
}

.contract__title {
  font-size: var(--fs-24);
}

.contract__state {
  color: var(--ink-soft);
  font-size: var(--fs-14);
  font-weight: 600;
}

.contract--agreed .contract__state,
.contract--signed .contract__state {
  color: var(--carbon);
}

.contract__terms {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
  margin: 0;
  padding-top: var(--space-4);
  border-top: 1px solid var(--rule);
}

.contract__terms dt {
  color: var(--ink-soft);
  font-size: var(--fs-12);
}

.contract__terms dd {
  margin: 0;
}

.contract__figure {
  color: var(--carbon);
  font-size: var(--fs-36);
  line-height: 1.05;
}

.contract__scope {
  grid-column: 1 / -1;
}

.contract__scope dd {
  white-space: pre-line;
  overflow-wrap: anywhere;
}

.contract__pending {
  color: var(--ink-soft);
  font-style: italic;
}

.contract__hint {
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.contract__confirm {
  width: 100%;
}

.contract__confirm:disabled:not([aria-busy='true']) {
  cursor: not-allowed;
}

.contract__signed {
  color: var(--carbon);
  font-weight: 600;
}

.contract__error {
  color: var(--hard);
  font-size: var(--fs-14);
  font-weight: 500;
}
</style>
