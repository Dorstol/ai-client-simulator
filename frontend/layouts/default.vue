<script setup lang="ts">
import { useAuthStore } from '~/stores/auth'

const { t } = useI18n()
const { user, isAuthenticated, logout } = useAuthStore()
const route = useRoute()
const localePath = useLocalePath()
const onLoginPage = computed(() => route.path === localePath('/login'))

const i18nHead = useLocaleHead({ dir: true, lang: true, seo: true })
useHead(() => ({
  htmlAttrs: {
    lang: i18nHead.value.htmlAttrs?.lang,
    dir: i18nHead.value.htmlAttrs?.dir,
  },
  link: [...(i18nHead.value.link ?? [])],
  meta: [...(i18nHead.value.meta ?? [])],
  titleTemplate: (title?: string) => (title ? `${title} – ${t('brand.name')}` : t('brand.name')),
}))
useSeoMeta({ description: () => t('app.metaDescription') })
</script>

<template>
  <div class="shell">
    <a class="skip-link" href="#main">{{ t('app.skipToContent') }}</a>

    <header class="topbar">
      <div class="topbar__inner">
        <BrandMark />
        <div class="topbar__end">
          <ClientOnly>
            <div v-if="isAuthenticated && user" class="session">
              <img
                v-if="user.picture"
                :src="user.picture"
                alt=""
                class="session__avatar"
                width="28"
                height="28"
                referrerpolicy="no-referrer"
              >
              <span class="session__name" :title="t('nav.account', { name: user.name })">
                {{ user.name }}
              </span>
              <button type="button" class="session__out" @click="logout()">
                {{ t('nav.signOut') }}
              </button>
            </div>
            <NuxtLinkLocale v-else-if="!onLoginPage" to="/login" class="session__in">
              {{ t('nav.signIn') }}
            </NuxtLinkLocale>
          </ClientOnly>
          <LocaleSwitcher />
        </div>
      </div>
    </header>

    <main id="main" class="page">
      <slot />
    </main>

    <footer class="footer">
      <div class="footer__inner">
        <p class="footer__notice">{{ t('sim.notice') }}</p>
        <p class="footer__legend">
          <span class="footer__mark" aria-hidden="true" />
          {{ t('sim.legend') }}
        </p>
      </div>
    </footer>
  </div>
</template>

<style scoped>
.shell {
  display: grid;
  grid-template-rows: auto 1fr auto;
  min-height: 100dvh;
}

.skip-link {
  position: absolute;
  top: var(--space-2);
  left: var(--space-2);
  z-index: 10;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-control);
  background: var(--carbon);
  color: var(--on-carbon);
  transform: translateY(-200%);
}

.skip-link:focus-visible {
  transform: none;
}

.topbar {
  border-bottom: 1px solid var(--rule);
  background: var(--paper);
}

.topbar__inner,
.footer__inner {
  width: 100%;
  max-width: var(--content-max);
  margin-inline: auto;
  padding-inline: var(--gutter);
}

.topbar__inner {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3) var(--space-5);
  min-height: 64px;
  padding-block: var(--space-3);
}

.topbar__end {
  display: flex;
  align-items: center;
  gap: var(--space-4);
}

.session {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--fs-14);
}

.session__avatar {
  border-radius: 50%;
  border: 1px solid var(--rule);
}

.session__name {
  max-width: 12rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
}

.session__out,
.session__in {
  padding: var(--space-1) var(--space-2);
  border: 0;
  border-radius: var(--radius-control);
  background: none;
  color: var(--carbon);
  font-size: var(--fs-14);
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
}

.session__out:hover,
.session__in:hover {
  background: var(--carbon-wash);
}

.page {
  width: 100%;
  max-width: var(--content-max);
  margin-inline: auto;
  padding: var(--space-7) var(--gutter) var(--space-8);
}

.footer {
  border-top: 1px solid var(--rule);
}

.footer__inner {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: var(--space-2) var(--space-6);
  padding-block: var(--space-5);
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.footer__notice {
  max-width: 60ch;
  color: var(--ink);
}

.footer__legend {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}

.footer__mark {
  width: 28px;
  border-top: var(--sim-dash);
}

@media (max-width: 30rem) {
  .topbar__inner {
    column-gap: var(--space-3);
  }

  .topbar__end {
    gap: var(--space-2);
  }

  .session__name {
    display: none;
  }
}
</style>
