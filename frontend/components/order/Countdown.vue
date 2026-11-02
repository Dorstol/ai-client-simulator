<script setup lang="ts">
import { deadlineState, msUntilNextTick } from '~/utils/order'

const props = defineProps<{
  deadlineAt: string
  /** Fixed current time in ms; without it the countdown keeps its own clock. */
  now?: number
}>()

const { t, localeProperties } = useI18n()
const language = computed(() => localeProperties.value.language ?? 'en-US')
const titleId = useId()

const deadlineMs = computed(() => Date.parse(props.deadlineAt))
const clock = ref(Date.now())
const state = computed(() => deadlineState(deadlineMs.value, props.now ?? clock.value))
const due = computed(() =>
  new Intl.DateTimeFormat(language.value, { dateStyle: 'medium', timeStyle: 'short' }).format(
    deadlineMs.value,
  ),
)

let timer: ReturnType<typeof setTimeout> | undefined

// Ticks land just after each displayed second changes, so the switch to overdue is never late.
function tick(): void {
  clock.value = Date.now()
  timer = setTimeout(tick, msUntilNextTick(deadlineMs.value, clock.value))
}

onMounted(() => {
  if (props.now === undefined) tick()
})

onBeforeUnmount(() => {
  clearTimeout(timer)
})
</script>

<template>
  <section
    class="countdown"
    :class="{ 'countdown--overdue': state.overdue }"
    :aria-labelledby="titleId"
  >
    <h2 :id="titleId" class="countdown__title">
      {{ state.overdue ? t('order.countdown.overdueTitle') : t('order.countdown.title') }}
    </h2>
    <p class="countdown__value figures" role="timer" aria-live="off">
      {{ t('order.countdown.value', { days: state.days, clock: state.clock }) }}
    </p>
    <p class="countdown__due">
      <time :datetime="deadlineAt">{{ t('order.countdown.due', { date: due }) }}</time>
    </p>
    <p v-if="state.overdue" class="countdown__note">{{ t('order.countdown.overdueNote') }}</p>
  </section>
</template>

<style scoped>
.countdown {
  display: grid;
  gap: var(--space-1);
  padding: var(--space-4) var(--space-5) var(--space-5);
  border: 1px solid var(--rule);
  border-top: 4px solid var(--carbon);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.countdown--overdue {
  border-top-color: var(--hard);
}

.countdown__title {
  color: var(--ink-soft);
  font-family: var(--font-body);
  font-size: var(--fs-14);
  font-weight: 600;
  letter-spacing: 0;
}

.countdown--overdue .countdown__title,
.countdown--overdue .countdown__value {
  color: var(--hard);
}

.countdown__value {
  font-size: clamp(var(--fs-36), 9vw, var(--fs-48));
  line-height: 1;
  white-space: nowrap;
}

.countdown__due {
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.countdown__note {
  margin-top: var(--space-2);
  font-size: var(--fs-14);
}
</style>
