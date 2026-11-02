<script setup lang="ts">
import { useAuthStore } from '~/stores/auth'

const { t } = useI18n()
const { user, status } = useAuthStore()

useHead(() => ({ title: t('home.metaTitle') }))
</script>

<template>
  <section class="home">
    <ClientOnly>
      <p v-if="status !== 'ready'" class="home__lead">{{ t('home.loading') }}</p>
      <template v-else-if="user">
        <h1 class="home__title">{{ t('home.greeting', { name: user.name }) }}</h1>
        <p class="home__lead">{{ t('home.lead') }}</p>
        <NuxtLinkLocale to="/feed" class="button button--primary">
          {{ t('home.feedCta') }}
        </NuxtLinkLocale>
      </template>
      <template v-else>
        <h1 class="home__title">{{ t('home.guestTitle') }}</h1>
        <p class="home__lead">{{ t('home.guestLead') }}</p>
        <NuxtLinkLocale to="/login" class="button button--primary">
          {{ t('home.guestCta') }}
        </NuxtLinkLocale>
      </template>
      <template #fallback>
        <p class="home__lead">{{ t('home.loading') }}</p>
      </template>
    </ClientOnly>
  </section>
</template>

<style scoped>
.home {
  display: grid;
  justify-items: start;
  gap: var(--space-5);
  max-width: 44rem;
}

.home__title {
  font-size: clamp(var(--fs-36), 6vw, var(--fs-60));
  line-height: 1;
}

.home__lead {
  max-width: 56ch;
  color: var(--ink-soft);
  font-size: var(--fs-18);
}
</style>
