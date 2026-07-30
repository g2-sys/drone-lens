const BASE_URL = ''  // Same origin — proxied in dev via Vite

async function request<T = any>(
  method: string,
  path: string,
  body?: any,
): Promise<T> {
  const opts: RequestInit = {
    method,
    headers: { 'Content-Type': 'application/json' },
  }
  if (body !== undefined) {
    opts.body = JSON.stringify(body)
  }

  const res = await fetch(`${BASE_URL}${path}`, opts)
  if (!res.ok) {
    const detail = await res.text()
    throw new Error(`${res.status}: ${detail}`)
  }
  return res.json()
}

export function useApi() {
  return {
    // Commands
    arm: () => request('POST', '/api/command/arm'),
    disarm: () => request('POST', '/api/command/disarm'),
    setMode: (mode: string) => request('POST', '/api/command/mode', { mode }),
    takeoff: (altitude: number) => request('POST', '/api/command/takeoff', { altitude }),
    startMission: () => request('POST', '/api/command/mission/start'),
    rtl: () => request('POST', '/api/command/rtl'),
    land: () => request('POST', '/api/command/land'),

    // Status
    getStatus: () => request('GET', '/api/status'),
    getConfig: () => request('GET', '/api/config'),

    // Generic
    get: <T = any>(path: string) => request<T>('GET', path),
    post: <T = any>(path: string, body?: any) => request<T>('POST', path, body),
    put: <T = any>(path: string, body?: any) => request<T>('PUT', path, body),
    del: <T = any>(path: string) => request<T>('DELETE', path),
  }
}
