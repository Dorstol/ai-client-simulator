<script setup lang="ts">
import { useFeedItemText } from '~/composables/useFeedItemText'
import type { FeedItem } from '~/utils/feed'

const props = withDefaults(
  defineProps<{
    item: FeedItem
    variant?: 'row' | 'card'
    /** Clock for the relative times; the feed page ticks it once a minute. */
    now?: number
  }>(),
  { variant: 'row', now: () => Date.now() },
)

const emit = defineEmits<{ open: [item: FeedItem] }>()

const { t } = useI18n()
const titleId = useId()
const simHint = computed(() => t('sim.hint'))
const { difficulty, budget, deadline, responses, lowestBid, viewing, online, waiting, posted } =
  useFeedItemText(
    () => props.item,
    () => props.now,
  )
</script>

<template>
  <article class="feed-row" :class="`feed-row--${variant}`" :aria-labelledby="titleId">
    <span class="feed-row__stripe" :class="`feed-row__stripe--${difficulty}`" aria-hidden="true" />

    <div class="feed-row__main">
      <div class="feed-row__head">
        <h3 :id="titleId" class="feed-row__title">
          <button type="button" class="feed-row__open" @click="emit('open', item)">
            {{ item.title }}
          </button>
        </h3>
        <span class="feed-row__difficulty" :class="`feed-row__difficulty--${difficulty}`">
          {{ t(`feed.difficulty.${difficulty}`) }}
        </span>
      </div>
      <p class="feed-row__brief">{{ item.description }}</p>
      <ul class="feed-row__chips" :aria-label="t('feed.row.stacks')">
        <li v-for="stack in item.stacks" :key="stack" class="feed-row__chip">{{ stack }}</li>
      </ul>
    </div>

    <dl class="feed-row__terms">
      <div>
        <dt class="visually-hidden">{{ t('feed.row.budget') }}</dt>
        <dd class="feed-row__budget figures">{{ budget }}</dd>
      </div>
      <div>
        <dt class="visually-hidden">{{ t('feed.row.deadline') }}</dt>
        <dd class="feed-row__deadline">{{ deadline }}</dd>
      </div>
    </dl>

    <div class="feed-row__market" role="group" :aria-label="t('feed.row.market')">
      <SimTag class="feed-row__simtag" aria-hidden="true" />
      <ul class="feed-row__signals">
        <li class="feed-row__signal feed-row__signal--responses">
          <span class="sim-value" :title="simHint">{{ responses }}</span>
        </li>
        <li class="feed-row__signal feed-row__signal--lowest-bid">
          <span class="sim-value" :title="simHint">{{ lowestBid }}</span>
        </li>
        <li v-if="online" class="feed-row__signal feed-row__signal--online">
          <span class="feed-row__dot" aria-hidden="true" />
          <span class="sim-value" :title="simHint">{{ online }}</span>
        </li>
        <li v-if="viewing" class="feed-row__signal feed-row__signal--viewing">
          <svg viewBox="0 0 24 24" class="feed-row__icon" aria-hidden="true">
            <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z" />
            <circle cx="12" cy="12" r="3" />
          </svg>
          <span class="sim-value" :title="simHint">{{ viewing }}</span>
        </li>
        <li v-if="waiting" class="feed-row__signal feed-row__signal--waiting">
          <svg viewBox="0 0 24 24" class="feed-row__icon" aria-hidden="true">
            <path
              d="M6 2h12M6 22h12M7 2c0 5 10 5 10 10S7 17 7 22M17 2c0 5-10 5-10 10s10 5 10 10"
            />
          </svg>
          <span class="sim-value" :title="simHint">{{ waiting }}</span>
        </li>
        <li class="feed-row__signal feed-row__signal--posted">
          <span class="sim-value" :title="simHint">{{ posted }}</span>
        </li>
      </ul>
    </div>
  </article>
</template>

<style scoped>
.feed-row {
  position: relative;
  display: grid;
  grid-template-columns: var(--feed-columns);
  column-gap: var(--space-5);
  min-height: var(--row-min-height);
  padding: var(--space-4) var(--space-4) var(--space-4) 0;
  background: var(--sheet);
  transition: background-color var(--dur-fast) var(--ease-out);
}

.feed-row:hover {
  background-color: color-mix(in srgb, var(--carbon) 4%, var(--sheet));
}

.feed-row:has(.feed-row__open:focus-visible) {
  outline: 2px solid var(--carbon);
  outline-offset: -2px;
}

.feed-row__stripe {
  grid-column: 1;
  grid-row: 1 / span 3;
  margin-block: calc(-1 * var(--space-4));
  background: var(--rule);
}

.feed-row__stripe--easy {
  background: var(--easy);
}

.feed-row__stripe--medium {
  background: var(--medium);
}

.feed-row__main {
  grid-column: 2;
  display: grid;
  align-content: start;
  gap: 2px;
  min-width: 0;
}

.feed-row__head {
  display: flex;
  align-items: baseline;
  gap: var(--space-3);
  min-width: 0;
}

.feed-row__title {
  min-width: 0;
  font-size: var(--fs-21);
  line-height: 1.2;
}

.feed-row__open {
  display: block;
  max-width: 100%;
  padding: 0;
  border: 0;
  background: none;
  color: var(--ink);
  font: inherit;
  text-align: start;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
}

/* The whole row opens the order; the title button stays the single focusable target. */
.feed-row__open::after {
  content: '';
  position: absolute;
  inset: 0;
}

.feed-row__open:focus-visible {
  outline: none;
}

.feed-row:hover .feed-row__open {
  color: var(--carbon);
}

.feed-row__difficulty {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 6px;
  color: var(--ink);
  font-size: var(--fs-12);
  font-weight: 600;
}

.feed-row__difficulty::before {
  content: '';
  width: 8px;
  height: 8px;
  border-radius: 2px;
  background: var(--rule);
}

.feed-row__difficulty--easy::before {
  background: var(--easy);
}

.feed-row__difficulty--medium::before {
  background: var(--medium);
}

.feed-row__brief {
  color: var(--ink-soft);
  font-size: var(--fs-14);
  line-height: 1.4;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.feed-row__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: var(--space-2) 0 0;
  padding: 0;
  list-style: none;
}

.feed-row__chip {
  padding: 1px var(--space-2) 2px;
  border-radius: var(--radius-chip);
  background: var(--carbon-wash);
  color: var(--carbon);
  font-size: 0.78125rem;
  font-weight: 500;
  line-height: 1.4;
}

.feed-row__terms {
  grid-column: 3;
  display: grid;
  align-content: start;
  gap: 2px;
  margin: 0;
}

.feed-row__terms dd {
  margin: 0;
}

.feed-row__budget {
  font-size: var(--fs-21);
  line-height: 1.15;
  white-space: nowrap;
}

.feed-row__deadline {
  font-size: var(--fs-14);
  font-weight: 500;
}

.feed-row__market {
  grid-column: 4;
  display: grid;
  align-content: start;
  gap: var(--space-2);
  padding-left: var(--space-4);
  border-left: var(--sim-dash);
  font-size: var(--fs-14);
  line-height: 1.35;
}

.feed-row__signals {
  display: flex;
  flex-wrap: wrap;
  gap: 3px var(--space-3);
  margin: 0;
  padding: 0;
  list-style: none;
}

.feed-row__signal {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.feed-row__signal--waiting,
.feed-row__signal--posted {
  flex-basis: 100%;
}

.feed-row__signal--posted {
  color: var(--ink-soft);
  font-size: var(--fs-12);
}

.feed-row__dot {
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--live);
}

.feed-row__icon {
  flex: none;
  width: 15px;
  height: 15px;
  fill: none;
  stroke: var(--ink-soft);
  stroke-width: 1.75;
  stroke-linecap: round;
  stroke-linejoin: round;
}

/* In the ledger the column header carries the tag once; rows keep it for assistive tech only. */
.feed-row--row .feed-row__simtag {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}

@media (max-width: 47.99rem) {
  .feed-row--row {
    grid-template-columns: var(--stripe-width) minmax(0, 1fr);
    row-gap: var(--space-2);
  }

  .feed-row--row .feed-row__terms {
    grid-column: 2;
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--space-1) var(--space-4);
  }

  .feed-row--row .feed-row__market {
    grid-column: 2;
    padding-left: var(--space-3);
  }

  .feed-row--row .feed-row__open {
    white-space: normal;
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
  }
}

/* Cards view: the same content stacked, the stripe on the top edge. */
.feed-row--card {
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: var(--stripe-width);
  align-content: start;
  row-gap: var(--space-4);
  height: 100%;
  padding: 0 0 var(--space-4);
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  overflow: hidden;
}

.feed-row--card > :not(.feed-row__stripe) {
  grid-column: 1;
  margin-inline: var(--space-4);
}

.feed-row--card .feed-row__stripe {
  grid-row: 1;
  margin: 0;
}

.feed-row--card .feed-row__head {
  flex-direction: column-reverse;
  align-items: flex-start;
  gap: var(--space-2);
}

.feed-row--card .feed-row__open,
.feed-row--card .feed-row__brief {
  white-space: normal;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.feed-row--card .feed-row__brief {
  margin-top: var(--space-1);
}

.feed-row--card .feed-row__terms {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-1) var(--space-4);
  padding-top: var(--space-3);
  border-top: 1px solid var(--rule);
}

.feed-row--card .feed-row__market {
  position: relative;
  margin-top: var(--space-2);
  padding: var(--space-4) var(--space-3) var(--space-3);
  border: var(--sim-dash);
  border-radius: var(--radius-sheet);
  background: var(--sim-wash);
}

.feed-row--card .feed-row__simtag {
  position: absolute;
  top: -11px;
  right: var(--space-3);
}
</style>
