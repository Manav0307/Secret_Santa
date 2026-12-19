import { http, HttpResponse } from 'msw'
import type { ExchangeView } from '../api/types'
import { WorkspacePage } from '../pages/Workspace/WorkspacePage'
import { LocationProbe, ME, renderWithProviders } from './render'
import { API, server } from './server'

/** Serves `view` from GET /exchanges/{id} and renders the workspace at `?tab=`. */
export function renderWorkspace(view: ExchangeView, tab?: string, state?: unknown) {
  server.use(http.get(`${API}/exchanges/${view.id}`, () => HttpResponse.json(view)))
  return renderWithProviders(
    <>
      <WorkspacePage />
      <LocationProbe />
    </>,
    {
      me: ME,
      path: '/exchanges/:id',
      route: { pathname: `/exchanges/${view.id}`, search: tab ? `?tab=${tab}` : '', state },
    },
  )
}

/** Records request bodies and headers sent to a route. */
export function recorder() {
  const calls: { body: unknown; headers: Headers; url: string }[] = []
  return {
    calls,
    async record(request: Request) {
      const text = await request.text()
      calls.push({ body: text ? JSON.parse(text) : null, headers: request.headers, url: request.url })
    },
  }
}
