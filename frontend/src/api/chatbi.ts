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

export type StreamChatBiOptions = {
  onEvent: (ev: ChatBiEvent) => void
  signal?: AbortSignal
  /** 续聊时传入上轮 SSE `start` 或接口返回的 `conversation_id`；省略则新建会话 */
  conversationId?: string | null
}

/** POST /chatbi/stream：解析 SSE（`data:` JSON），逐条回调。 */
export async function streamChatBi(query: string, opts: StreamChatBiOptions): Promise<void> {
  const body: Record<string, unknown> = { query: query.trim() }
  const cid = (opts.conversationId ?? '').trim()
  if (cid) body.conversation_id = cid

  const res = await fetch(apiUrl('/chatbi/stream'), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    },
    body: JSON.stringify(body),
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

export type ConversationSummary = {
  conversation_id: string
  puid: string
  created_at: string
  updated_at: string
}

export type ConversationTurn = {
  turn_index: number
  user_query?: string
  final_answer?: string
  /** 与流式 SSE 步骤对齐的思考过程行（需 include_thinking=true） */
  thinking_trace?: string[]
  state?: { terminal?: string }
  [key: string]: unknown
}

export type ConversationTurnsPayload = {
  ok?: boolean
  conversation_id: string
  turn_count: number
  turns: ConversationTurn[]
}

/** GET /chatbi/conversations：当前服务端固定 puid 下的会话列表。 */
export async function fetchConversationList(options?: {
  limit?: number
  offset?: number
}): Promise<ConversationSummary[]> {
  const lim = options?.limit ?? 100
  const off = options?.offset ?? 0
  const q = new URLSearchParams({ limit: String(lim), offset: String(off) })
  const res = await fetch(apiUrl(`/chatbi/conversations?${q}`))
  if (!res.ok) throw new Error(await res.text())
  const data = (await res.json()) as { conversations?: ConversationSummary[] }
  return data.conversations ?? []
}

/** GET /chatbi/conversations/:id/turns：该会话全部轮次。 */
export async function fetchConversationTurns(
  conversationId: string,
  opts?: { includeThinking?: boolean; includeLlmTraces?: boolean },
): Promise<ConversationTurnsPayload> {
  const q = new URLSearchParams()
  if (opts?.includeThinking) q.set('include_thinking', 'true')
  if (opts?.includeLlmTraces) q.set('include_llm_traces', 'true')
  const suffix = q.toString() ? `?${q}` : ''
  const res = await fetch(
    apiUrl(`/chatbi/conversations/${encodeURIComponent(conversationId.trim())}/turns${suffix}`),
  )
  if (!res.ok) throw new Error(await res.text())
  return (await res.json()) as ConversationTurnsPayload
}

/** DELETE /chatbi/conversations/:id */
export async function deleteConversationApi(conversationId: string): Promise<void> {
  const res = await fetch(
    apiUrl(`/chatbi/conversations/${encodeURIComponent(conversationId.trim())}`),
    { method: 'DELETE' },
  )
  if (!res.ok) throw new Error(await res.text())
}

/** POST /chatbi/run：一次性 JSON。 */
export async function runChatBiSync(
  query: string,
  conversationId?: string | null,
): Promise<ChatBiEvent> {
  const body: Record<string, unknown> = { query: query.trim() }
  const cid = (conversationId ?? '').trim()
  if (cid) body.conversation_id = cid

  const res = await fetch(apiUrl('/chatbi/run'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) throw new Error(await res.text())
  return (await res.json()) as ChatBiEvent
}
