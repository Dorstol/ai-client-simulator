<script setup lang="ts">
import { useAuthStore } from '~/stores/auth'
import { ApiError } from '~/utils/api'
import { takeOAuthState } from '~/utils/oauthState'

type Phase = 'pending' | 'missing' | 'denied' | 'rejected' | 'network' | 'state'

const ERROR_KEYS: Record<Exclude<Phase, 'pending'>, string> = {
  missing: 'callback.errorMissingCode',
  denied: 'callback.errorDenied',
  rejected: 'callback.errorRejected',
  network: 'callback.errorNetwork',
  state: 'callback.errorState',
}

// `error` values: Google's own (access_denied when consent is refused) and the backend's
// missing_code; anything else is a sign-in Google did not confirm.
const FORWARDED_ERRORS: Record<string, Phase> = {
  access_denied: 'denied',
  missing_code: 'missing',
}

const { t } = useI18n()
const nuxtApp = useNuxtApp()
const route = useRoute()
const router = useRouter()
const localePath = useLocalePath()
const { completeLogin, isAuthenticated } = useAuthStore()
const phase = ref<Phase>('pending')

useHead(() => ({ title: t('callback.metaTitle') }))
useSeoMeta({ robots: 'noindex' })

const queryValue = (value: unknown): string => (typeof value === 'string' ? value : '')

onMounted(async () => {
  const code = queryValue(route.query.code)
  const state = queryValue(route.query.state)
  const error = queryValue(route.query.error)
  const expected = takeOAuthState()
  // Keep the one-time code out of the address bar and the history before using it.
  await router.replace({ path: route.path, query: {}, hash: route.hash })
  if (error) {
    phase.value = FORWARDED_ERRORS[error] ?? 'rejected'
    return
  }
  if (!expected || state !== expected) {
    phase.value = 'state'
    return
  }
  if (!code) {
    phase.value = 'missing'
    return
  }
  try {
    await completeLogin(code)
  } catch (error) {
    console.warn('[auth] Google code exchange failed', error)
    const unreachable = error instanceof ApiError && (error.status === 0 || error.status >= 500)
    phase.value = unreachable ? 'network' : 'rejected'
    return
  }
  if (!isAuthenticated.value) {
    phase.value = 'rejected'
    return
  }
  await nuxtApp.runWithContext(() => navigateTo(localePath('/'), { replace: true }))
})
</script>

<template>
  <section class="callback" :aria-busy="phase === 'pending'">
    <template v-if="phase === 'pending'">
      <h1 class="callback__title">{{ t('callback.pendingTitle') }}</h1>
      <div class="callback__progress" role="progressbar" :aria-label="t('callback.pendingTitle')" />
      <p class="callback__lead">{{ t('callback.pendingLead') }}</p>
    </template>
    <template v-else>
      <h1 class="callback__title">{{ t('callback.errorTitle') }}</h1>
      <p class="callback__lead callback__lead--error" role="alert">{{ t(ERROR_KEYS[phase]) }}</p>
      <NuxtLinkLocale to="/login" class="button button--primary">
        {{ t('callback.back') }}
      </NuxtLinkLocale>
    </template>
  </section>
</template>

<style scoped>
.callback {
  display: grid;
  justify-items: start;
  gap: var(--space-5);
  max-width: 34rem;
  padding-top: var(--space-7);
}

.callback__title {
  font-size: clamp(var(--fs-36), 6vw, var(--fs-60));
  line-height: 1;
}

.callback__lead {
  color: var(--ink-soft);
  font-size: var(--fs-18);
}

.callback__lead--error {
  color: var(--ink);
}

.callback__progress {
  position: relative;
  width: 100%;
  height: 3px;
  overflow: hidden;
  background: var(--rule);
}

.callback__progress::after {
  content: '';
  position: absolute;
  inset: 0;
  width: 35%;
  background: var(--carbon);
  animation: sweep 1.1s var(--ease-in-out) infinite;
}

@keyframes sweep {
  from {
    transform: translateX(-100%);
  }
  to {
    transform: translateX(290%);
  }
}
</style>
