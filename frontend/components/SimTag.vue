<script setup lang="ts">
const { t } = useI18n()
</script>

<template>
  <span class="sim-tag" :title="t('sim.hint')">{{ t('sim.label') }}</span>
</template>

<style scoped>
.sim-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px var(--space-2) 2px;
  border: var(--sim-dash);
  border-radius: var(--radius-chip);
  background: var(--sheet);
  color: var(--sim);
  font-family: var(--font-body);
  font-size: var(--fs-12);
  font-weight: 600;
  line-height: 1.3;
  white-space: nowrap;
  cursor: help;
}
</style>
