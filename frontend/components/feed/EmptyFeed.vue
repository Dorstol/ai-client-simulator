<script setup lang="ts">
import type { EmptyFeedReason } from '~/utils/feed'

const props = defineProps<{ reason: EmptyFeedReason }>()
const emit = defineEmits<{ reset: [] }>()

const { t } = useI18n()
const titleId = useId()

const COPY_KEYS: Record<EmptyFeedReason, string> = {
  'no-profile': 'noProfile',
  filtered: 'filtered',
  exhausted: 'exhausted',
}
const copy = computed(() => `feed.empty.${COPY_KEYS[props.reason]}`)
</script>

<template>
  <section class="empty-feed" :class="`empty-feed--${reason}`" :aria-labelledby="titleId">
    <div class="empty-feed__spike" aria-hidden="true">
      <span class="empty-feed__sheet" />
      <span class="empty-feed__sheet" />
    </div>
    <div class="empty-feed__copy">
      <h2 :id="titleId" class="empty-feed__title">{{ t(`${copy}Title`) }}</h2>
      <p class="empty-feed__body">{{ t(`${copy}Body`) }}</p>
      <button
        v-if="reason === 'filtered'"
        type="button"
        class="button button--quiet empty-feed__cta"
        @click="emit('reset')"
      >
        {{ t(`${copy}Cta`) }}
      </button>
      <NuxtLinkLocale v-else to="/profile" class="button button--primary empty-feed__cta">
        {{ t(`${copy}Cta`) }}
      </NuxtLinkLocale>
    </div>
  </section>
</template>

<style scoped>
.empty-feed {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  gap: var(--space-6);
  padding: var(--space-7) var(--space-5);
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

/* An empty order spike: two blank slips, one ruled like a form, nothing written on them. */
.empty-feed__spike {
  position: relative;
  width: 104px;
  height: 120px;
}

.empty-feed__sheet {
  position: absolute;
  inset: 8px 0 0 12px;
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background:
    repeating-linear-gradient(
      to bottom,
      transparent 0 21px,
      var(--rule) 21px 22px
    )
    0 26px / 100% calc(100% - 34px) no-repeat,
    var(--sheet);
}

.empty-feed__sheet:first-child {
  inset: 0 12px 8px 0;
  border-color: color-mix(in srgb, var(--carbon) 35%, transparent);
  background: var(--carbon-wash);
  transform: rotate(-4deg);
}

.empty-feed--no-profile .empty-feed__sheet:last-child {
  border-top: 6px solid var(--carbon);
}

.empty-feed__copy {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  max-width: 52ch;
}

.empty-feed__title {
  font-size: var(--fs-24);
  line-height: 1.1;
}

.empty-feed__body {
  color: var(--ink-soft);
}

.empty-feed__cta {
  margin-top: var(--space-2);
}

@media (max-width: 36rem) {
  .empty-feed {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-5);
    padding: var(--space-6) var(--space-4);
  }

  .empty-feed__spike {
    width: 80px;
    height: 92px;
  }
}
</style>
