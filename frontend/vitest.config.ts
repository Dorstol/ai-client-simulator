import { defineVitestConfig } from '@nuxt/test-utils/config'

// Pure modules run in plain node; files that need a booted Nuxt app opt in with
// `// @vitest-environment nuxt` at the top.
export default defineVitestConfig({
  test: {
    include: ['tests/**/*.test.ts'],
    environment: 'node',
    environmentOptions: {
      nuxt: {
        domEnvironment: 'happy-dom',
      },
    },
  },
})
