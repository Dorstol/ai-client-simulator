<script setup lang="ts">
import { useApiClient } from '~/composables/useApi'
import {
  DELIVERY_LIMITS,
  deliverFailure,
  type DeliverErrorKind,
  type DeliverField,
  type Order,
} from '~/utils/order'

const props = defineProps<{ orderId: string }>()

const emit = defineEmits<{
  delivered: [order: Order]
  /** The order changed on the server; the page should reload it. */
  stale: []
}>()

type FieldErrorKind = 'urlRequired' | 'stackRequired' | DeliverErrorKind

const FIELDS: readonly DeliverField[] = ['url', 'repo', 'stack']

const { t } = useI18n()
const api = useApiClient()
const ids = {
  title: useId(),
  url: useId(),
  repo: useId(),
  stack: useId(),
}

const values = reactive<Record<DeliverField, string>>({ url: '', repo: '', stack: '' })
const fieldErrors = reactive<Record<DeliverField, FieldErrorKind | null>>({
  url: null,
  repo: null,
  stack: null,
})
const formError = ref<{ kind: DeliverErrorKind; apiMessage: string | null } | null>(null)
const pending = ref(false)

const inputs = {
  url: useTemplateRef<HTMLInputElement>('urlInput'),
  repo: useTemplateRef<HTMLInputElement>('repoInput'),
  stack: useTemplateRef<HTMLInputElement>('stackInput'),
}

const errorId = (field: DeliverField): string => `${ids[field]}-error`
const hintId = (field: DeliverField): string => `${ids[field]}-hint`

function describedBy(field: DeliverField): string {
  return fieldErrors[field] ? `${hintId(field)} ${errorId(field)}` : hintId(field)
}

function edit(field: DeliverField, value: string): void {
  values[field] = value
  fieldErrors[field] = null
}

async function focusFirstInvalid(): Promise<void> {
  const field = FIELDS.find((name) => fieldErrors[name] !== null)
  if (!field) return
  await nextTick()
  inputs[field].value?.focus()
}

async function submit(): Promise<void> {
  if (pending.value) return
  formError.value = null
  for (const field of FIELDS) fieldErrors[field] = null
  const url = values.url.trim()
  const repo = values.repo.trim()
  const stack = values.stack.trim()
  if (url === '') fieldErrors.url = 'urlRequired'
  if (stack === '') fieldErrors.stack = 'stackRequired'
  if (fieldErrors.url || fieldErrors.stack) {
    await focusFirstInvalid()
    return
  }

  pending.value = true
  try {
    const order = await api.request<Order>(`/orders/${encodeURIComponent(props.orderId)}/deliver`, {
      method: 'POST',
      body: { url, repo_url: repo === '' ? null : repo, declared_stack: stack },
    })
    emit('delivered', order)
  } catch (error) {
    const failure = deliverFailure(error)
    if (failure.field) fieldErrors[failure.field] = failure.kind
    else formError.value = { kind: failure.kind, apiMessage: failure.apiMessage }
    if (failure.stale) emit('stale')
  } finally {
    pending.value = false
  }
  await focusFirstInvalid()
}
</script>

<template>
  <section class="deliver" :aria-labelledby="ids.title">
    <h2 :id="ids.title" class="deliver__title">{{ t('order.deliver.title') }}</h2>
    <p class="deliver__lead">{{ t('order.deliver.lead') }}</p>

    <form class="deliver__form" novalidate @submit.prevent="submit">
      <fieldset class="deliver__fields" :disabled="pending">
        <div class="deliver__field">
          <label :for="ids.url" class="deliver__label">{{ t('order.deliver.url') }}</label>
          <input
            :id="ids.url"
            ref="urlInput"
            name="url"
            type="url"
            inputmode="url"
            autocomplete="url"
            spellcheck="false"
            class="deliver__input"
            required
            :maxlength="DELIVERY_LIMITS.url"
            :placeholder="t('order.deliver.urlPlaceholder')"
            :value="values.url"
            :aria-invalid="fieldErrors.url ? 'true' : undefined"
            :aria-describedby="describedBy('url')"
            @input="edit('url', ($event.target as HTMLInputElement).value)"
          >
          <p :id="hintId('url')" class="deliver__hint">{{ t('order.deliver.urlHint') }}</p>
          <p v-if="fieldErrors.url" :id="errorId('url')" class="deliver__field-error">
            {{ t(`order.deliver.errors.${fieldErrors.url}`) }}
          </p>
        </div>

        <div class="deliver__field">
          <label :for="ids.repo" class="deliver__label">{{ t('order.deliver.repo') }}</label>
          <input
            :id="ids.repo"
            ref="repoInput"
            name="repo_url"
            type="url"
            inputmode="url"
            autocomplete="off"
            spellcheck="false"
            class="deliver__input"
            :maxlength="DELIVERY_LIMITS.repo"
            :value="values.repo"
            :aria-invalid="fieldErrors.repo ? 'true' : undefined"
            :aria-describedby="describedBy('repo')"
            @input="edit('repo', ($event.target as HTMLInputElement).value)"
          >
          <p :id="hintId('repo')" class="deliver__hint">{{ t('order.deliver.repoHint') }}</p>
          <p v-if="fieldErrors.repo" :id="errorId('repo')" class="deliver__field-error">
            {{ t(`order.deliver.errors.${fieldErrors.repo}`) }}
          </p>
        </div>

        <div class="deliver__field">
          <label :for="ids.stack" class="deliver__label">{{ t('order.deliver.stack') }}</label>
          <input
            :id="ids.stack"
            ref="stackInput"
            name="declared_stack"
            type="text"
            autocomplete="off"
            class="deliver__input"
            required
            :maxlength="DELIVERY_LIMITS.stack"
            :value="values.stack"
            :aria-invalid="fieldErrors.stack ? 'true' : undefined"
            :aria-describedby="describedBy('stack')"
            @input="edit('stack', ($event.target as HTMLInputElement).value)"
          >
          <p :id="hintId('stack')" class="deliver__hint">{{ t('order.deliver.stackHint') }}</p>
          <p v-if="fieldErrors.stack" :id="errorId('stack')" class="deliver__field-error">
            {{ t(`order.deliver.errors.${fieldErrors.stack}`) }}
          </p>
        </div>

        <p v-if="formError" class="deliver__form-error" role="alert">
          {{
            formError.kind === 'api' && formError.apiMessage
              ? formError.apiMessage
              : t(`order.deliver.errors.${formError.kind === 'api' ? 'unknown' : formError.kind}`)
          }}
        </p>

        <button
          type="submit"
          class="button button--primary deliver__submit"
          :aria-busy="pending"
        >
          {{ pending ? t('order.deliver.submitting') : t('order.deliver.submit') }}
        </button>
      </fieldset>
    </form>
  </section>
</template>

<style scoped>
.deliver {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5) var(--space-5);
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.deliver__title {
  font-size: var(--fs-24);
}

.deliver__lead {
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.deliver__fields {
  display: grid;
  gap: var(--space-4);
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}

.deliver__field {
  display: grid;
  gap: var(--space-1);
}

.deliver__label {
  font-weight: 600;
}

.deliver__input {
  width: 100%;
  min-height: 44px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--rule);
  border-radius: var(--radius-control);
  background: var(--paper);
  color: var(--ink);
  font: inherit;
}

.deliver__input:hover {
  border-color: var(--ink-soft);
}

.deliver__input:focus-visible {
  border-color: var(--carbon);
  outline-offset: 0;
}

.deliver__input[aria-invalid='true'] {
  border-color: var(--hard);
}

.deliver__input::placeholder {
  color: var(--ink-soft);
  opacity: 0.7;
}

.deliver__fields:disabled .deliver__input {
  opacity: 0.6;
}

.deliver__hint {
  color: var(--ink-soft);
  font-size: var(--fs-12);
}

.deliver__field-error,
.deliver__form-error {
  color: var(--hard);
  font-size: var(--fs-14);
  font-weight: 500;
  overflow-wrap: anywhere;
}

.deliver__submit {
  width: 100%;
}
</style>
