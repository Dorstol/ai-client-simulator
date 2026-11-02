<script setup lang="ts">
const { t } = useI18n()
</script>

<template>
  <NuxtLinkLocale to="/" class="brand" :aria-label="t('brand.name')">
    <i18n-t keypath="brand.mark" tag="span" scope="global" aria-hidden="true">
      <template #framed>
        <span class="brand__framed">{{ t('brand.framed') }}</span>
      </template>
    </i18n-t>
  </NuxtLinkLocale>
</template>

<style scoped>
.brand {
  display: inline-flex;
  align-items: center;
  font-family: var(--font-display);
  font-size: var(--fs-24);
  font-weight: 600;
  line-height: 1;
  letter-spacing: -0.005em;
  color: var(--ink);
  text-decoration: none;
  white-space: nowrap;
}

@media (max-width: 30rem) {
  .brand {
    font-size: var(--fs-21);
  }
}

.brand__framed {
  display: inline-block;
  margin-inline: 0.12em;
  padding: 0.08em 0.24em 0.12em;
  border: var(--sim-dash);
  border-radius: var(--radius-sheet);
  color: var(--sim);
}
</style>
