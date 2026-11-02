<script setup lang="ts">
import { formatMoney, splitCountdown } from '~/utils/format'

const DEADLINE_MS = 3 * 24 * 60 * 60 * 1000
const PRINT_MS = 720
const STACK = ['HTML', 'CSS', 'JavaScript']
const BUDGET_CENTS = 12_000
const LOWEST_BID_CENTS = 4_500
const RESPONSES = 7
const VIEWING = 4

const { t, localeProperties } = useI18n()
const language = computed(() => localeProperties.value.language ?? 'en-US')
const budget = computed(() => formatMoney(BUDGET_CENTS, language.value))
const lowestBid = computed(() => formatMoney(LOWEST_BID_CENTS, language.value))

const remainingMs = ref(DEADLINE_MS)
const countdown = computed(() => splitCountdown(remainingMs.value))
let startTimer: ReturnType<typeof setTimeout> | undefined
let tickTimer: ReturnType<typeof setInterval> | undefined

// The deadline starts once the slip has printed: the one moment of unprompted motion.
onMounted(() => {
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  startTimer = setTimeout(
    () => {
      const startedAt = Date.now()
      tickTimer = setInterval(() => {
        remainingMs.value = DEADLINE_MS - (Date.now() - startedAt)
      }, 1000)
    },
    reduced ? 0 : PRINT_MS,
  )
})

onBeforeUnmount(() => {
  clearTimeout(startTimer)
  clearInterval(tickTimer)
})
</script>

<template>
  <figure class="dispatch">
    <div class="dispatch__slot" aria-hidden="true" />
    <div class="dispatch__window">
      <article class="slip" :aria-label="t('slip.label')">
        <span class="slip__stripe" aria-hidden="true" />

        <header class="slip__head">
          <span class="slip__label">{{ t('slip.label') }}</span>
          <span class="slip__difficulty">{{ t('slip.difficulty') }}</span>
        </header>

        <h2 class="slip__title">{{ t('slip.title') }}</h2>
        <p class="slip__brief">{{ t('slip.brief') }}</p>

        <ul class="slip__stack">
          <li v-for="tech in STACK" :key="tech" class="slip__chip">{{ tech }}</li>
        </ul>

        <dl class="slip__terms">
          <div>
            <dt>{{ t('slip.budget') }}</dt>
            <dd class="figures">{{ budget }}</dd>
          </div>
          <div>
            <dt>{{ t('slip.deadline') }}</dt>
            <dd class="figures" role="timer" aria-live="off">
              {{ t('slip.deadlineValue', { days: countdown.days, clock: countdown.clock }) }}
            </dd>
          </div>
        </dl>

        <section class="market" :aria-label="t('slip.market')">
          <SimTag class="market__tag" />
          <dl class="market__bids">
            <div>
              <dt>{{ t('slip.responses') }}</dt>
              <dd class="figures"><span class="sim-value">{{ RESPONSES }}</span></dd>
            </div>
            <div>
              <dt>{{ t('slip.lowestBid') }}</dt>
              <dd class="figures"><span class="sim-value">{{ lowestBid }}</span></dd>
            </div>
          </dl>
          <ul class="market__signals">
            <li>
              <span class="market__dot" aria-hidden="true" />
              <span class="sim-value">{{ t('slip.online') }}</span>
            </li>
            <li>
              <svg viewBox="0 0 24 24" class="market__icon" aria-hidden="true">
                <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z" />
                <circle cx="12" cy="12" r="3" />
              </svg>
              <span class="sim-value">{{ t('slip.viewing', { count: VIEWING }) }}</span>
            </li>
            <li>
              <svg viewBox="0 0 24 24" class="market__icon" aria-hidden="true">
                <path d="M6 2h12M6 22h12M7 2c0 5 10 5 10 10S7 17 7 22M17 2c0 5-10 5-10 10s10 5 10 10" />
              </svg>
              <span class="sim-value">{{ t('slip.waits') }}</span>
            </li>
          </ul>
          <i18n-t keypath="slip.client" tag="p" scope="global" class="market__client">
            <template #name>
              <span class="sim-value">{{ t('slip.clientName') }}</span>
            </template>
          </i18n-t>
        </section>
      </article>
    </div>
  </figure>
</template>

<style scoped>
.dispatch {
  position: relative;
  margin: 0;
  max-width: 27rem;
  width: 100%;
}

.dispatch__slot {
  position: relative;
  z-index: 2;
  height: 12px;
  margin-inline: -10px;
  border-radius: 999px;
  background: var(--ink);
  box-shadow: inset 0 -3px 0 rgb(0 0 0 / 0.35);
}

/* Clips the slip so it emerges from under the slot. */
.dispatch__window {
  position: relative;
  margin-top: -6px;
  padding: 0 14px 18px 0;
  overflow: hidden;
}

/* The carbon copy underneath: offset and slightly skewed, like a real duplicate. */
.dispatch__window::before {
  content: '';
  position: absolute;
  inset: 10px 4px 6px 12px;
  border: 1px solid color-mix(in srgb, var(--carbon) 35%, transparent);
  border-radius: var(--radius-sheet);
  background: var(--carbon-wash);
  transform: rotate(1.2deg);
  transform-origin: top left;
}

.slip {
  position: relative;
  display: grid;
  gap: var(--space-4);
  padding: var(--space-6) var(--space-5) var(--space-5) calc(var(--space-5) + var(--stripe-width));
  border-radius: 0 0 var(--radius-sheet) var(--radius-sheet);
  background: var(--sheet);
  box-shadow: 0 0 0 1px var(--rule);
  animation: print var(--dur-print) var(--ease-out) both;
}

.slip__stripe {
  position: absolute;
  inset: 0 auto 0 0;
  width: var(--stripe-width);
  background: var(--easy);
}

.slip__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  font-size: var(--fs-14);
  color: var(--ink-soft);
}

.slip__difficulty {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--ink);
  font-weight: 600;
}

.slip__difficulty::before {
  content: '';
  width: 8px;
  height: 8px;
  border-radius: 2px;
  background: var(--easy);
}

.slip__title {
  font-size: clamp(var(--fs-24), 4.2vw, var(--fs-36));
  line-height: 1.02;
}

.slip__brief {
  color: var(--ink-soft);
  font-size: var(--fs-14);
  line-height: 1.45;
}

.slip__stack {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.slip__chip {
  padding: 2px var(--space-2);
  border-radius: var(--radius-chip);
  background: var(--carbon-wash);
  color: var(--carbon);
  font-size: 0.78125rem;
  font-weight: 500;
}

.slip__terms,
.market__bids {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
  margin: 0;
}

.slip__terms {
  padding-top: var(--space-4);
  border-top: 1px solid var(--rule);
}

dt {
  color: var(--ink-soft);
  font-size: var(--fs-12);
}

dd {
  margin: 0;
}

.slip__terms dd {
  font-size: clamp(1.75rem, 8vw, var(--fs-36));
  line-height: 1.05;
  white-space: nowrap;
}

@media (max-width: 30rem) {
  .slip {
    padding-inline: calc(var(--space-4) + var(--stripe-width)) var(--space-4);
  }

  .slip__terms {
    grid-template-columns: auto minmax(0, 1fr);
    column-gap: var(--space-5);
  }
}

.market {
  position: relative;
  display: grid;
  gap: var(--space-3);
  padding: var(--space-5) var(--space-4) var(--space-4);
  border: var(--sim-dash);
  border-radius: var(--radius-sheet);
  background: var(--sim-wash);
}

.market__tag {
  position: absolute;
  top: -11px;
  right: var(--space-3);
}

.market__bids dd {
  font-size: var(--fs-24);
  line-height: 1.1;
}

.market__signals {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: var(--fs-14);
}

.market__signals li {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.market__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--live);
}

.market__icon {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: var(--ink-soft);
  stroke-width: 1.75;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.market__client {
  font-size: var(--fs-14);
  color: var(--ink-soft);
}

@keyframes print {
  from {
    transform: translateY(-100%);
  }
  to {
    transform: translateY(0);
  }
}
</style>
