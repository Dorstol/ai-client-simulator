import { isUnsafeProxyPath } from '~/server/utils/proxyPath'

// The backend has no CORS layer, so the browser calls it same-origin through this proxy.
// The target comes from runtime config (NUXT_BACKEND_URL), so one build serves any backend.
export default defineEventHandler((event) => {
  if (isUnsafeProxyPath(event.path)) {
    setResponseStatus(event, 400)
    return { detail: { code: 'INVALID_PATH', message: 'The request path is not allowed' } }
  }
  const { backendUrl } = useRuntimeConfig(event)
  // The browser follows backend redirects itself (for example the Google callback's redirect to
  // the frontend); following them here would fetch arbitrary targets from the server.
  return proxyRequest(event, `${backendUrl.replace(/\/+$/, '')}${event.path}`, {
    fetchOptions: { redirect: 'manual' },
  })
})
