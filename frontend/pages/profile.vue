<script setup lang="ts">
import { useApiClient } from '~/composables/useApi'
import { ApiError } from '~/utils/api'
import {
  GRADES,
  SPECIALTIES,
  STACK_SUGGESTIONS,
  addStacks,
  PROFILE_LIMITS,
  emptyProfileForm,
  profileToForm,
  toProfileUpdate,
  validateProfile,
  type Profile,
  type ProfileErrors,
  type ProfileForm,
} from '~/utils/profile'

definePageMeta({ middleware: 'auth' })

const GRADE_ERROR_ID = 'profile-grade-error'
const STACKS_ERROR_ID = 'profile-stacks-error'
const STACKS_HINT_ID = 'profile-stacks-hint'

const { t } = useI18n()
const api = useApiClient()

useHead(() => ({ title: t('profile.metaTitle') }))

type LoadState = 'loading' | 'ready' | 'error'
type SaveState = 'idle' | 'saving' | 'saved' | 'invalid' | 'error'

const loadState = ref<LoadState>('loading')
const saveState = ref<SaveState>('idle')
const form = ref<ProfileForm>(emptyProfileForm())
const stackDraft = ref('')
const attempted = ref(false)
const stackInput = ref<HTMLInputElement | null>(null)
let savedSnapshot: string | null = null

const errors = computed<ProfileErrors>(() => (attempted.value ? validateProfile(form.value) : {}))
const suggestions = computed(() =>
  STACK_SUGGESTIONS.filter((stack) => !form.value.stacks.includes(stack)),
)
const stacksDescribedBy = computed(() =>
  [STACKS_HINT_ID, errors.value.stacks ? STACKS_ERROR_ID : null].filter(Boolean).join(' '),
)

async function load(): Promise<void> {
  loadState.value = 'loading'
  try {
    form.value = profileToForm(await api.request<Profile>('/profile'))
    loadState.value = 'ready'
  } catch (error) {
    if (error instanceof ApiError && error.code === 'PROFILE_NOT_FOUND') {
      form.value = emptyProfileForm()
      loadState.value = 'ready'
      return
    }
    console.warn('[profile] could not load the profile', error)
    loadState.value = 'error'
  }
}

function commitStacks(): void {
  form.value.stacks = addStacks(form.value.stacks, stackDraft.value)
  stackDraft.value = ''
}

// A typed comma finishes the entry, like Enter.
function onStackInput(): void {
  if (stackDraft.value.includes(',')) commitStacks()
}

function removeStack(stack: string): void {
  form.value.stacks = form.value.stacks.filter((entry) => entry !== stack)
  stackInput.value?.focus()
}

async function save(): Promise<void> {
  if (stackDraft.value.trim() !== '') commitStacks()
  attempted.value = true
  if (Object.keys(validateProfile(form.value)).length > 0) {
    saveState.value = 'invalid'
    return
  }
  saveState.value = 'saving'
  try {
    const saved = await api.request<Profile>('/profile', {
      method: 'PUT',
      body: toProfileUpdate(form.value),
    })
    form.value = profileToForm(saved)
    savedSnapshot = JSON.stringify(form.value)
    attempted.value = false
    saveState.value = 'saved'
  } catch (error) {
    const rejected = error instanceof ApiError && error.status === 422
    if (!rejected) console.warn('[profile] could not save the profile', error)
    saveState.value = rejected ? 'invalid' : 'error'
  }
}

// The confirmation stays until the user edits the form again.
watch(
  form,
  () => {
    if (saveState.value === 'saved' && JSON.stringify(form.value) !== savedSnapshot) {
      saveState.value = 'idle'
    }
  },
  { deep: true },
)

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="profile">
    <header class="profile__head">
      <h1 class="profile__title">{{ t('profile.title') }}</h1>
      <p class="profile__lead">{{ t('profile.lead') }}</p>
    </header>

    <p v-if="loadState === 'loading'" class="profile__status" role="status">
      {{ t('profile.loading') }}
    </p>

    <section v-else-if="loadState === 'error'" class="profile__load-error" role="alert">
      <p>{{ t('profile.loadError') }}</p>
      <button type="button" class="button button--quiet profile__retry" @click="load">
        {{ t('profile.retry') }}
      </button>
    </section>

    <form v-else class="profile__form" novalidate @submit.prevent="save">
      <fieldset class="profile__section">
        <legend class="profile__legend">{{ t('profile.specialty.legend') }}</legend>
        <div class="profile__options">
          <label v-for="specialty in SPECIALTIES" :key="specialty" class="profile__option">
            <input v-model="form.specialty" type="radio" name="specialty" :value="specialty">
            <span class="profile__option-label">{{ t(`profile.specialty.${specialty}`) }}</span>
          </label>
        </div>
        <p class="profile__hint">{{ t('profile.specialty.hint') }}</p>
      </fieldset>

      <fieldset
        class="profile__section"
        :aria-describedby="errors.grade ? GRADE_ERROR_ID : undefined"
      >
        <legend class="profile__legend">{{ t('profile.grade.legend') }}</legend>
        <div class="profile__options profile__options--grades">
          <label v-for="grade in GRADES" :key="grade" class="profile__option">
            <input v-model="form.grade" type="radio" name="grade" :value="grade">
            <span class="profile__option-label">{{ t(`profile.grade.${grade}`) }}</span>
            <span class="profile__option-hint">{{ t(`profile.grade.${grade}Hint`) }}</span>
          </label>
        </div>
        <p v-if="errors.grade" :id="GRADE_ERROR_ID" class="profile__field-error">
          {{ t('profile.grade.required') }}
        </p>
      </fieldset>

      <div class="profile__section">
        <label class="profile__legend" for="profile-stack">{{ t('profile.stacks.label') }}</label>
        <p :id="STACKS_HINT_ID" class="profile__hint">{{ t('profile.stacks.hint') }}</p>

        <ul v-if="form.stacks.length > 0" class="profile__chips" :aria-label="t('profile.stacks.chosen')">
          <li v-for="stack in form.stacks" :key="stack" class="profile__chip">
            <span class="profile__chip-label">{{ stack }}</span>
            <button
              type="button"
              class="profile__remove"
              :aria-label="t('profile.stacks.remove', { stack })"
              @click="removeStack(stack)"
            >
              <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" /></svg>
            </button>
          </li>
        </ul>

        <div class="profile__stack-entry">
          <input
            id="profile-stack"
            ref="stackInput"
            v-model="stackDraft"
            name="stack"
            type="text"
            autocomplete="off"
            autocapitalize="none"
            spellcheck="false"
            class="profile__input"
            :placeholder="t('profile.stacks.placeholder')"
            :aria-invalid="errors.stacks ? 'true' : undefined"
            :aria-describedby="stacksDescribedBy"
            @input="onStackInput"
            @keydown.enter.prevent="commitStacks"
          >
          <button type="button" class="button button--quiet profile__add" @click="commitStacks">
            {{ t('profile.stacks.add') }}
          </button>
        </div>
        <p v-if="errors.stacks" :id="STACKS_ERROR_ID" class="profile__field-error">
          {{ t('profile.stacks.required') }}
        </p>

        <div v-if="suggestions.length > 0" class="profile__suggestions">
          <span class="profile__hint">{{ t('profile.stacks.suggestions') }}</span>
          <button
            v-for="stack in suggestions"
            :key="stack"
            type="button"
            class="profile__suggestion"
            :data-stack="stack"
            :aria-label="t('profile.stacks.suggest', { stack })"
            @click="form.stacks = addStacks(form.stacks, stack)"
          >
            <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 3v10M3 8h10" /></svg>
            {{ stack }}
          </button>
        </div>
      </div>

      <div class="profile__section">
        <label class="profile__legend" for="profile-bio">{{ t('profile.bio.label') }}</label>
        <p id="profile-bio-hint" class="profile__hint">{{ t('profile.bio.hint') }}</p>
        <textarea
          id="profile-bio"
          v-model="form.bio"
          name="bio"
          rows="4"
          :maxlength="PROFILE_LIMITS.bio"
          class="profile__input profile__bio"
          aria-describedby="profile-bio-hint"
        />
      </div>

      <label class="profile__check">
        <input v-model="form.email_notifications" type="checkbox" name="email_notifications">
        <span>{{ t('profile.email.label') }}</span>
      </label>

      <footer class="profile__actions">
        <button
          type="submit"
          class="button button--primary profile__save"
          :disabled="saveState === 'saving'"
          :aria-busy="saveState === 'saving'"
        >
          {{ saveState === 'saving' ? t('profile.saving') : t('profile.save') }}
        </button>
        <p v-if="saveState === 'saved'" class="profile__saved" role="status">
          <span>{{ t('profile.saved') }}</span>
          <NuxtLinkLocale to="/feed">{{ t('profile.toFeed') }}</NuxtLinkLocale>
        </p>
        <p
          v-else-if="saveState === 'invalid' || saveState === 'error'"
          class="profile__form-error"
          role="alert"
        >
          {{ saveState === 'invalid' ? t('profile.invalid') : t('profile.saveError') }}
        </p>
      </footer>
    </form>
  </div>
</template>

<style scoped>
.profile {
  display: grid;
  gap: var(--space-6);
  max-width: 44rem;
}

.profile__head {
  display: grid;
  gap: var(--space-2);
}

.profile__title {
  font-size: clamp(var(--fs-36), 5vw, var(--fs-48));
  line-height: 1;
}

.profile__lead {
  max-width: 56ch;
  color: var(--ink-soft);
}

.profile__status {
  color: var(--ink-soft);
}

.profile__load-error {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  padding: var(--space-5);
  border: 1px solid var(--rule);
  border-left: 4px solid var(--hard);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.profile__form {
  display: grid;
  border: 1px solid var(--rule);
  border-radius: var(--radius-sheet);
  background: var(--sheet);
}

.profile__section,
.profile__check,
.profile__actions {
  margin: 0;
  padding: var(--space-5);
  border: 0;
  border-bottom: 1px solid var(--rule);
}

.profile__section {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
}

.profile__legend {
  padding: 0;
  font-family: var(--font-display);
  font-size: var(--fs-21);
  font-weight: 600;
  line-height: 1.2;
}

/* A floated legend is laid out as an ordinary grid item, so it takes the section's gap. */
legend.profile__legend {
  float: left;
  width: 100%;
}

.profile__hint {
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.profile__options {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(13rem, 100%), 1fr));
  gap: var(--space-3);
}

.profile__option {
  position: relative;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  column-gap: var(--space-3);
  row-gap: 2px;
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--rule);
  border-radius: var(--radius-control);
  background: var(--paper);
  cursor: pointer;
  transition:
    border-color var(--dur-fast) var(--ease-out),
    background-color var(--dur-fast) var(--ease-out);
}

.profile__option:hover {
  border-color: var(--ink-soft);
}

.profile__option:has(input:checked) {
  border-color: var(--carbon);
  background: var(--carbon-wash);
  box-shadow: inset 4px 0 0 var(--carbon);
}

.profile__option input {
  grid-row: span 2;
  width: 18px;
  height: 18px;
  margin: 0;
  accent-color: var(--carbon);
}

.profile__option-label {
  font-weight: 600;
}

.profile__option-hint {
  grid-column: 2;
  color: var(--ink-soft);
  font-size: var(--fs-14);
}

.profile__field-error {
  color: var(--hard);
  font-size: var(--fs-14);
  font-weight: 500;
}

.profile__chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  list-style: none;
}

.profile__chip {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px 2px 2px var(--space-2);
  border-radius: var(--radius-chip);
  background: var(--carbon-wash);
  color: var(--carbon);
  font-size: var(--fs-14);
  font-weight: 500;
}

.profile__remove {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 0;
  border-radius: var(--radius-chip);
  background: none;
  color: inherit;
  cursor: pointer;
}

.profile__remove:hover {
  background: var(--carbon-wash);
}

.profile__remove svg,
.profile__suggestion svg {
  width: 12px;
  height: 12px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
}

.profile__stack-entry {
  display: flex;
  gap: var(--space-2);
}

.profile__input {
  width: 100%;
  min-width: 0;
  min-height: 44px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--rule);
  border-radius: var(--radius-control);
  background: var(--paper);
  color: var(--ink);
  font: inherit;
}

.profile__input:focus-visible {
  border-color: var(--carbon);
  outline-offset: -1px;
}

.profile__input[aria-invalid='true'] {
  border-color: var(--hard);
}

.profile__add {
  min-height: 44px;
  padding-block: var(--space-2);
}

.profile__suggestions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}

.profile__suggestion {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-height: 32px;
  padding: 2px var(--space-2);
  border: 1px dashed var(--rule);
  border-radius: var(--radius-chip);
  background: none;
  color: var(--ink);
  font-size: var(--fs-14);
  cursor: pointer;
}

.profile__suggestion:hover {
  border-color: var(--carbon);
  border-style: solid;
  color: var(--carbon);
}

.profile__bio {
  resize: vertical;
  line-height: 1.5;
}

.profile__check {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  cursor: pointer;
}

.profile__check input {
  flex: none;
  width: 18px;
  height: 18px;
  margin: 3px 0 0;
  accent-color: var(--carbon);
}

.profile__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3) var(--space-5);
  border-bottom: 0;
  background: var(--paper);
}

.profile__saved {
  display: inline-flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  font-weight: 500;
}

.profile__saved span::before {
  content: '';
  display: inline-block;
  width: 8px;
  height: 8px;
  margin-right: var(--space-2);
  border-radius: 50%;
  background: var(--easy);
  vertical-align: 0.1em;
}

.profile__saved a {
  font-weight: 600;
}

.profile__form-error {
  max-width: 44ch;
  color: var(--hard);
  font-size: var(--fs-14);
  font-weight: 500;
}

@media (max-width: 30rem) {
  .profile__section,
  .profile__check,
  .profile__actions {
    padding: var(--space-4);
  }

  .profile__save {
    width: 100%;
  }
}
</style>
