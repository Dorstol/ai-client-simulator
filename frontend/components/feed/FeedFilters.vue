<script setup lang="ts">
import type { Ref } from 'vue'
import {
  DEADLINE_OPTIONS,
  DIFFICULTIES,
  EMPTY_FILTERS,
  hasActiveFilters,
  type FeedFilterState,
} from '~/utils/feed'

const props = defineProps<{
  modelValue: FeedFilterState
  /** Technologies seen in the feed so far; selected ones are always listed too. */
  stackOptions: string[]
}>()

const emit = defineEmits<{ 'update:modelValue': [value: FeedFilterState] }>()

const { t, localeProperties } = useI18n()
const errorId = useId()

const stacks = computed(() =>
  [...new Set([...props.stackOptions, ...props.modelValue.stacks])].sort(),
)
const active = computed(() => hasActiveFilters(props.modelValue))

// Budgets are virtual US dollars (formatMoney); Intl supplies the symbol for each locale.
const currencySymbol = computed(
  () =>
    new Intl.NumberFormat(localeProperties.value.language ?? 'en-US', {
      style: 'currency',
      currency: 'USD',
    })
      .formatToParts(0)
      .find((part) => part.type === 'currency')?.value ?? '',
)

function update(patch: Partial<FeedFilterState>): void {
  emit('update:modelValue', { ...props.modelValue, ...patch })
}

function toggleStack(stack: string): void {
  const selected = props.modelValue.stacks
  update({
    stacks: selected.includes(stack)
      ? selected.filter((entry) => entry !== stack)
      : [...selected, stack],
  })
}

const budgetFrom = ref('')
const budgetTo = ref('')
const budgetInvalid = ref(false)

function parseAmount(text: string | number): number | null {
  const trimmed = String(text).trim()
  if (trimmed === '') return null
  const amount = Number(trimmed)
  return Number.isFinite(amount) && amount >= 0 ? Math.floor(amount) : null
}

// Each field follows its own bound only, so applying one bound never wipes what is being typed
// in the other field.
function syncField(field: Ref<string>, bound: () => number | null): void {
  watch(
    bound,
    (value) => {
      if (parseAmount(field.value) === value) return
      field.value = value === null ? '' : String(value)
      budgetInvalid.value = false
    },
    { immediate: true },
  )
}

syncField(budgetFrom, () => props.modelValue.budgetMin)
syncField(budgetTo, () => props.modelValue.budgetMax)

function commitBudget(): void {
  const budgetMin = parseAmount(budgetFrom.value)
  const budgetMax = parseAmount(budgetTo.value)
  if (budgetMin !== null && budgetMax !== null && budgetMin > budgetMax) {
    budgetInvalid.value = true
    return
  }
  budgetInvalid.value = false
  if (budgetMin === props.modelValue.budgetMin && budgetMax === props.modelValue.budgetMax) return
  update({ budgetMin, budgetMax })
}

function onDeadline(event: Event): void {
  const value = (event.target as HTMLSelectElement).value
  update({ maxDeadlineDays: DEADLINE_OPTIONS.find((days) => String(days) === value) ?? null })
}

const difficultyChoices = computed(() => [
  { value: '', label: t('feed.filters.difficultyAny') },
  ...DIFFICULTIES.map((difficulty) => ({
    value: difficulty,
    label: t(`feed.difficulty.${difficulty}`),
  })),
])

function onDifficulty(value: string): void {
  update({ difficulty: DIFFICULTIES.find((difficulty) => difficulty === value) ?? null })
}
</script>

<template>
  <form class="filters" :aria-label="t('feed.filters.label')" @submit.prevent="commitBudget">
    <fieldset class="filters__group filters__group--stacks">
      <legend class="filters__label">{{ t('feed.filters.stack') }}</legend>
      <div v-if="stacks.length > 0" class="filters__stacks">
        <button
          v-for="stack in stacks"
          :key="stack"
          type="button"
          class="filters__stack"
          :data-stack="stack"
          :aria-pressed="modelValue.stacks.includes(stack)"
          @click="toggleStack(stack)"
        >
          {{ stack }}
        </button>
      </div>
      <p v-else class="filters__hint">{{ t('feed.filters.stackEmpty') }}</p>
    </fieldset>

    <fieldset class="filters__group">
      <legend class="filters__label">{{ t('feed.filters.budget') }}</legend>
      <div class="filters__budget">
        <label class="filters__amount">
          <span class="filters__affix">{{ t('feed.filters.budgetFrom') }}</span>
          <span class="filters__affix filters__affix--currency" aria-hidden="true">
            {{ currencySymbol }}
          </span>
          <input
            v-model="budgetFrom"
            name="budget_from"
            type="number"
            inputmode="numeric"
            min="0"
            step="1"
            :aria-invalid="budgetInvalid ? 'true' : undefined"
            :aria-describedby="budgetInvalid ? errorId : undefined"
            @change="commitBudget"
          >
        </label>
        <label class="filters__amount">
          <span class="filters__affix">{{ t('feed.filters.budgetTo') }}</span>
          <span class="filters__affix filters__affix--currency" aria-hidden="true">
            {{ currencySymbol }}
          </span>
          <input
            v-model="budgetTo"
            name="budget_to"
            type="number"
            inputmode="numeric"
            min="0"
            step="1"
            :aria-invalid="budgetInvalid ? 'true' : undefined"
            :aria-describedby="budgetInvalid ? errorId : undefined"
            @change="commitBudget"
          >
        </label>
      </div>
      <p v-if="budgetInvalid" :id="errorId" class="filters__error" role="alert">
        {{ t('feed.filters.budgetInvalid') }}
      </p>
    </fieldset>

    <label class="filters__group">
      <span class="filters__label">{{ t('feed.filters.deadline') }}</span>
      <select
        name="deadline"
        class="filters__select"
        :value="modelValue.maxDeadlineDays ?? ''"
        @change="onDeadline"
      >
        <option value="">{{ t('feed.filters.deadlineAny') }}</option>
        <option v-for="days in DEADLINE_OPTIONS" :key="days" :value="String(days)">
          {{ t('feed.filters.deadlineUpTo', { count: days }, days) }}
        </option>
      </select>
    </label>

    <fieldset class="filters__group">
      <legend class="filters__label">{{ t('feed.filters.difficulty') }}</legend>
      <div class="filters__segments">
        <label
          v-for="choice in difficultyChoices"
          :key="choice.value"
          class="filters__segment"
          :class="choice.value && `filters__segment--${choice.value}`"
        >
          <input
            type="radio"
            name="difficulty"
            class="visually-hidden"
            :value="choice.value"
            :checked="(modelValue.difficulty ?? '') === choice.value"
            @change="onDifficulty(choice.value)"
          >
          <span>{{ choice.label }}</span>
        </label>
      </div>
    </fieldset>

    <button
      v-if="active"
      type="button"
      class="filters__reset"
      @click="emit('update:modelValue', { ...EMPTY_FILTERS, stacks: [] })"
    >
      {{ t('feed.filters.reset') }}
    </button>
  </form>
</template>

<style scoped>
.filters {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: var(--space-4) var(--space-5);
  padding: var(--space-4);
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.filters__group {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}

.filters__group--stacks {
  flex: 1 1 100%;
}

/* A floated legend is laid out as an ordinary grid item, so legends and labels line up. */
legend.filters__label {
  float: left;
  width: 100%;
}

.filters__label {
  padding: 0;
  color: var(--ink-soft);
  font-size: var(--fs-12);
  font-weight: 600;
}

.filters__stacks {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.filters__stack {
  min-height: 32px;
  padding: 2px var(--space-3);
  border: 1px solid var(--rule);
  border-radius: var(--radius-chip);
  background: var(--sheet);
  color: var(--ink);
  font-size: var(--fs-14);
  font-weight: 500;
  cursor: pointer;
  transition:
    background-color var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out),
    transform var(--dur-fast) var(--ease-out);
}

.filters__stack:hover {
  border-color: var(--carbon);
}

.filters__stack:active {
  transform: translateY(1px);
}

.filters__stack[aria-pressed='true'] {
  border-color: var(--carbon);
  background: var(--carbon);
  color: var(--on-carbon);
}

.filters__hint {
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.filters__budget {
  display: flex;
  gap: var(--space-2);
}

.filters__amount {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  min-height: 40px;
  padding-inline: var(--space-3);
  border: 1px solid var(--rule);
  border-radius: var(--radius-control);
  background: var(--paper);
}

.filters__amount:focus-within {
  border-color: var(--carbon);
  outline: 2px solid var(--carbon);
  outline-offset: -1px;
}

.filters__amount:has([aria-invalid='true']) {
  border-color: var(--hard);
}

.filters__affix {
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.filters__affix--currency {
  margin-left: var(--space-1);
  color: var(--ink);
  font-weight: 600;
}

.filters__amount input {
  width: 4.5rem;
  min-width: 0;
  padding: var(--space-2) 0;
  border: 0;
  background: none;
  color: var(--ink);
  font-family: var(--font-display);
  font-size: var(--fs-18);
  font-variant-numeric: tabular-nums;
  font-weight: 600;
  -moz-appearance: textfield;
  appearance: textfield;
}

.filters__amount input::-webkit-outer-spin-button,
.filters__amount input::-webkit-inner-spin-button {
  margin: 0;
  -webkit-appearance: none;
}

.filters__amount input:focus-visible {
  outline: none;
}

.filters__error {
  max-width: 34ch;
  color: var(--hard);
  font-size: var(--fs-12);
  font-weight: 500;
}

.filters__select {
  min-height: 40px;
  padding: var(--space-2) var(--space-6) var(--space-2) var(--space-3);
  border: 1px solid var(--rule);
  border-radius: var(--radius-control);
  background:
    linear-gradient(45deg, transparent 50%, var(--ink-soft) 50%) right 16px center / 5px 5px
      no-repeat,
    linear-gradient(-45deg, transparent 50%, var(--ink-soft) 50%) right 11px center / 5px 5px
      no-repeat,
    var(--paper);
  color: var(--ink);
  font: inherit;
  font-size: var(--fs-14);
  appearance: none;
}

.filters__segments {
  display: flex;
  border: 1px solid var(--rule);
  border-radius: var(--radius-control);
  background: var(--paper);
  overflow: hidden;
}

.filters__segment {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 38px;
  padding-inline: var(--space-3);
  color: var(--ink-soft);
  font-size: var(--fs-14);
  font-weight: 500;
  cursor: pointer;
  transition:
    background-color var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}

.filters__segment + .filters__segment {
  border-left: 1px solid var(--rule);
}

.filters__segment--easy::before,
.filters__segment--medium::before {
  content: '';
  width: 8px;
  height: 8px;
  border-radius: 2px;
}

.filters__segment--easy::before {
  background: var(--easy);
}

.filters__segment--medium::before {
  background: var(--medium);
}

.filters__segment:hover {
  color: var(--ink);
}

.filters__segment:has(input:checked) {
  background: var(--sheet);
  color: var(--carbon);
  font-weight: 700;
  box-shadow: inset 0 -3px 0 var(--carbon);
}

.filters__segment:has(input:focus-visible) {
  outline: 2px solid var(--carbon);
  outline-offset: -2px;
}

.filters__reset {
  min-height: 40px;
  margin-left: auto;
  padding: var(--space-2) var(--space-3);
  border: 0;
  border-radius: var(--radius-control);
  background: none;
  color: var(--carbon);
  font-size: var(--fs-14);
  font-weight: 600;
  cursor: pointer;
}

.filters__reset:hover {
  background: var(--carbon-wash);
}

@media (max-width: 30rem) {
  .filters {
    gap: var(--space-4);
  }

  .filters__group,
  .filters__budget,
  .filters__select {
    flex: 1 1 100%;
  }

  .filters__amount {
    flex: 1 1 0;
  }

  .filters__amount input {
    width: 100%;
  }

  .filters__reset {
    margin-left: 0;
  }
}
</style>
