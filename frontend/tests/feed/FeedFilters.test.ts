// @vitest-environment nuxt
import { mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, describe, expect, it } from 'vitest'
import FeedFilters from '~/components/feed/FeedFilters.vue'
import { EMPTY_FILTERS, type FeedFilterState } from '~/utils/feed'
import { hardcodedAttributes, leftoverText, markerMessages, readLocale } from '../support/markers'

const OPTIONS = ['html', 'css', 'vue']

const mountFilters = (modelValue: FeedFilterState = { ...EMPTY_FILTERS }) =>
  mountSuspended(FeedFilters, { props: { modelValue, stackOptions: OPTIONS } })

const lastEmitted = (wrapper: Awaited<ReturnType<typeof mountFilters>>) =>
  wrapper.emitted<[FeedFilterState]>('update:modelValue')?.at(-1)?.[0]

afterEach(() => {
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('FeedFilters', () => {
  it('adds a stack when its chip is pressed', async () => {
    const filters = await mountFilters()

    await filters.get('[data-stack="css"]').trigger('click')

    expect(lastEmitted(filters)?.stacks).toEqual(['css'])
  })

  it('removes a selected stack when its chip is pressed again', async () => {
    const filters = await mountFilters({ ...EMPTY_FILTERS, stacks: ['html', 'css'] })

    expect(filters.get('[data-stack="html"]').attributes('aria-pressed')).toBe('true')
    await filters.get('[data-stack="html"]').trigger('click')

    expect(lastEmitted(filters)?.stacks).toEqual(['css'])
  })

  it('also lists a selected stack that is not among the options', async () => {
    const filters = await mountFilters({ ...EMPTY_FILTERS, stacks: ['svelte'] })

    expect(filters.get('[data-stack="svelte"]').attributes('aria-pressed')).toBe('true')
  })

  it('emits the budget bounds in whole units', async () => {
    const filters = await mountFilters()

    await filters.get('input[name="budget_from"]').setValue('50')
    expect(lastEmitted(filters)).toMatchObject({ budgetMin: 50, budgetMax: null })
  })

  it('clears a budget bound when its field is emptied', async () => {
    const filters = await mountFilters({ ...EMPTY_FILTERS, budgetMax: 200 })

    await filters.get('input[name="budget_to"]').setValue('')

    expect(lastEmitted(filters)?.budgetMax).toBeNull()
  })

  it('refuses an inverted budget range and says how to fix it', async () => {
    const filters = await mountFilters({ ...EMPTY_FILTERS, budgetMax: 100 })

    await filters.get('input[name="budget_from"]').setValue('300')

    expect(filters.emitted('update:modelValue')).toBeUndefined()
    const error = filters.get('.filters__error')
    expect(error.text()).toBe(
      'The lower budget is above the upper one. Lower it or raise the upper one.',
    )
    expect(filters.get('input[name="budget_from"]').attributes('aria-invalid')).toBe('true')
    expect(filters.get('input[name="budget_from"]').attributes('aria-describedby')).toBe(
      error.attributes('id'),
    )
  })

  it('keeps what is typed in one budget field when the other one is applied', async () => {
    const filters = await mountFilters()
    const to = filters.get<HTMLInputElement>('input[name="budget_to"]')
    to.element.value = '100'
    await to.trigger('input')

    await filters.get('input[name="budget_from"]').setValue('500')
    await filters.setProps({ modelValue: { ...EMPTY_FILTERS, budgetMin: 500 } })

    expect(to.element.value).toBe('100')
    await to.trigger('change')
    expect(filters.find('.filters__error').exists()).toBe(true)
  })

  it('shows bounds that change from outside, such as a cleared URL', async () => {
    const filters = await mountFilters({ ...EMPTY_FILTERS, budgetMin: 50, budgetMax: 200 })

    await filters.setProps({ modelValue: { ...EMPTY_FILTERS } })

    expect(filters.get<HTMLInputElement>('input[name="budget_from"]').element.value).toBe('')
    expect(filters.get<HTMLInputElement>('input[name="budget_to"]').element.value).toBe('')
  })

  it('emits the chosen deadline, and null for any deadline', async () => {
    const filters = await mountFilters({ ...EMPTY_FILTERS, maxDeadlineDays: 3 })

    await filters.get('select[name="deadline"]').setValue('7')
    expect(lastEmitted(filters)?.maxDeadlineDays).toBe(7)

    await filters.get('select[name="deadline"]').setValue('')
    expect(lastEmitted(filters)?.maxDeadlineDays).toBeNull()
  })

  it('emits the chosen difficulty, and null for any difficulty', async () => {
    const filters = await mountFilters({ ...EMPTY_FILTERS, difficulty: 'easy' })

    await filters.get('input[name="difficulty"][value="medium"]').setValue(true)
    expect(lastEmitted(filters)?.difficulty).toBe('medium')

    await filters.get('input[name="difficulty"][value=""]').setValue(true)
    expect(lastEmitted(filters)?.difficulty).toBeNull()
  })

  it('offers to clear only active filters, and clears all of them', async () => {
    expect((await mountFilters()).find('.filters__reset').exists()).toBe(false)

    const filters = await mountFilters({ ...EMPTY_FILTERS, stacks: ['vue'], difficulty: 'easy' })
    await filters.get('.filters__reset').trigger('click')

    expect(lastEmitted(filters)).toEqual(EMPTY_FILTERS)
  })

  it('has no hardcoded text', async () => {
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))
    const filters = await mountFilters({ ...EMPTY_FILTERS, budgetMax: 100, stacks: ['html'] })
    await filters.get('input[name="budget_from"]').setValue('300')

    // The currency symbol comes from Intl.NumberFormat, like every formatted amount.
    const data = [...OPTIONS, '$']

    expect(filters.text()).toContain('⟦feed.filters.budgetInvalid⟧')
    expect(leftoverText(filters.text(), data)).toBe('')
    expect(hardcodedAttributes(filters.element, data)).toEqual([])
  })
})
