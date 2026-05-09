export type ChatBiEvent = Record<string, unknown>

export function apiUrl(path: string): string {
  const raw = import.meta.env.VITE_API_BASE as string | undefined
  const base = (raw?.replace(/\/$/, '') || 'http://127.0.0.1:8000').trim()
  const p = path.startsWith('/') ? path : `/${path}`
  return `${base}${p}`
}

function emitBlock(block: string, onEvent: (ev: ChatBiEvent) => void): void {
  for (const line of block.split('\n')) {
    const t = line.trim()
    if (!t.startsWith('data:')) continue
    const json = t.slice(5).trim()
    if (!json) continue
    try {
      onEvent(JSON.parse(json) as ChatBiEvent)
    } catch {
      onEvent({ event: 'parse_error', raw: json })
    }
  }
}

/** POST /chatbi/stream：解析 SSE（`data:` JSON），逐条回调。 */
export async function streamChatBi(
  query: string,
  opts: { onEvent: (ev: ChatBiEvent) => void; signal?: AbortSignal },
): Promise<void> {
  const res = await fetch(apiUrl('/chatbi/stream'), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    },
    body: JSON.stringify({ query }),
    signal: opts.signal,
  })
  if (!res.ok) {
    const t = await res.text()
    throw new Error(t || `HTTP ${res.status}`)
  }
  const reader = res.body?.getReader()
  if (!reader) throw new Error('响应无 body，无法流式读取')

  const dec = new TextDecoder()
  let buf = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buf += dec.decode(value, { stream: true })
    const parts = buf.split('\n\n')
    buf = parts.pop() ?? ''
    for (const block of parts) {
      if (block.trim()) emitBlock(block, opts.onEvent)
    }
  }
  buf += dec.decode()
  if (buf.trim()) emitBlock(buf, opts.onEvent)
}

/** POST /chatbi/run：一次性 JSON。 */
export async function runChatBiSync(query: string): Promise<ChatBiEvent> {
  const res = await fetch(apiUrl('/chatbi/run'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query }),
  })
  if (!res.ok) throw new Error(await res.text())
  return (await res.json()) as ChatBiEvent
}
