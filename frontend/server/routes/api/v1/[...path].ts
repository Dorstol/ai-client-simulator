// The backend has no CORS layer, so the browser calls it same-origin through this proxy.
// The target comes from runtime config (NUXT_BACKEND_URL), so one build serves any backend.
export default defineEventHandler((event) => {
  const { backendUrl } = useRuntimeConfig(event)
  return proxyRequest(event, `${backendUrl.replace(/\/+$/, '')}${event.path}`)
})
