<script setup lang="ts">
import { useAuthStore } from '~/stores/auth'

const { t } = useI18n()
const { isAuthenticated, signIn } = useAuthStore()
const localePath = useLocalePath()
const pending = ref(false)
const failed = ref(false)

useHead(() => ({ title: t('login.metaTitle') }))

if (import.meta.client) {
  watch(
    isAuthenticated,
    (signedIn) => {
      if (signedIn) void navigateTo(localePath('/'), { replace: true })
    },
    { immediate: true },
  )
}

async function startSignIn(): Promise<void> {
  pending.value = true
  failed.value = false
  try {
    await signIn()
  } catch (error) {
    console.warn('[auth] could not start Google sign-in', error)
    failed.value = true
    pending.value = false
  }
}
</script>

<template>
  <div class="login">
    <section class="login__pitch">
      <h1 class="login__title">{{ t('login.title') }}</h1>
      <p class="login__lead">{{ t('login.lead') }}</p>

      <div class="login__action">
        <button
          type="button"
          class="button button--primary login__google"
          :disabled="pending"
          :aria-busy="pending"
          @click="startSignIn"
        >
          <span class="login__g"><GoogleMark /></span>
          {{ pending ? t('login.pending') : t('login.cta') }}
        </button>
        <p v-if="failed" class="login__error" role="alert">{{ t('login.error') }}</p>
      </div>

      <p class="login__note">{{ t('login.timeNote') }}</p>
    </section>

    <OrderSlip class="login__slip" />
  </div>
</template>

<style scoped>
.login {
  display: grid;
  gap: var(--space-8);
  align-items: start;
}

.login__pitch {
  display: grid;
  gap: var(--space-5);
  max-width: 38rem;
}

.login__title {
  font-size: clamp(var(--fs-48), 7.5vw, var(--fs-72));
  font-weight: 600;
  line-height: 0.95;
  letter-spacing: -0.015em;
}

.login__lead {
  max-width: 52ch;
  color: var(--ink-soft);
  font-size: var(--fs-18);
  line-height: 1.55;
}

.login__action {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  padding-top: var(--space-2);
}

.login__google {
  padding-left: var(--space-2);
}

.login__g {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 4px;
  background: #ffffff;
}

.login__error {
  max-width: 48ch;
  color: var(--hard);
  font-size: var(--fs-14);
  font-weight: 500;
}

.login__note {
  padding-top: var(--space-4);
  border-top: 1px solid var(--rule);
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.login__slip {
  justify-self: center;
}

@media (min-width: 60rem) {
  .login {
    grid-template-columns: minmax(0, 7fr) minmax(0, 5fr);
    gap: var(--space-8);
    padding-top: var(--space-5);
  }

  .login__slip {
    justify-self: end;
  }
}
</style>
