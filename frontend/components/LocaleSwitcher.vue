<script setup lang="ts">
const { locale, locales, t } = useI18n()
const switchLocalePath = useSwitchLocalePath()

const options = computed(() =>
  locales.value.map((entry) =>
    typeof entry === 'string'
      ? { code: entry, name: entry }
      : { code: entry.code, name: entry.name ?? entry.code },
  ),
)
const activeIndex = computed(() =>
  Math.max(
    0,
    options.value.findIndex((option) => option.code === locale.value),
  ),
)
</script>

<template>
  <nav
    class="locales"
    :aria-label="t('nav.language')"
    :style="{ '--active': activeIndex, '--count': options.length }"
  >
    <NuxtLink
      v-for="option in options"
      :key="option.code"
      :to="switchLocalePath(option.code)"
      :hreflang="option.code"
      :aria-current="option.code === locale ? 'true' : undefined"
      class="locales__option"
    >
      <span aria-hidden="true">{{ option.code }}</span>
      <span class="visually-hidden" :lang="option.code">{{ option.code }} {{ option.name }}</span>
    </NuxtLink>
    <span class="locales__bar" aria-hidden="true" />
  </nav>
</template>

<style scoped>
.locales {
  position: relative;
  display: grid;
  grid-template-columns: repeat(var(--count), minmax(2rem, 1fr));
  border: 1px solid var(--rule);
  border-radius: var(--radius-control);
  background: var(--sheet);
  overflow: hidden;
}

.locales__option {
  display: grid;
  place-items: center;
  min-height: 36px;
  padding-inline: var(--space-2);
  color: var(--ink-soft);
  font-size: var(--fs-14);
  font-weight: 500;
  text-decoration: none;
  transition: color var(--dur-base) var(--ease-out);
}

.locales__option:hover {
  color: var(--ink);
}

.locales__option[aria-current='true'] {
  color: var(--carbon);
  font-weight: 700;
}

.locales__option:focus-visible {
  outline-offset: -3px;
}

.locales__bar {
  position: absolute;
  left: 0;
  bottom: 0;
  width: calc(100% / var(--count));
  height: 3px;
  background: var(--carbon);
  transform: translateX(calc(var(--active) * 100%));
  transition: transform var(--dur-base) var(--ease-out);
}
</style>
