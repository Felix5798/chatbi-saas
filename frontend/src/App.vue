<script setup lang="ts">
import { ref, nextTick, computed, onMounted, watch } from 'vue'
import type { ChatBiEvent, ConversationSummary, ConversationTurn } from './api/chatbi'
import {
  apiUrl,
  streamChatBi,
  fetchConversationList,
  fetchConversationTurns,
  deleteConversationApi,
} from './api/chatbi'

type MsgRole = 'user' | 'assistant'

type ChatMessage = {
  id: string
  role: MsgRole
  /** 对用户：问题全文；对助手：最终可见回复（流式中会更新） */
  text: string
  /** 阶段日志（步骤 / 进度），默认折叠 */
  details: string[]
  status: 'streaming' | 'done' | 'error'
  terminal?: string
}

const apiHint = apiUrl('')
const conversationId = ref<string | null>(null)
const input = ref('')
const messages = ref<ChatMessage[]>([])
const listRef = ref<HTMLElement | null>(null)
const loading = ref(false)
const errorBanner = ref('')
const showTrace = ref(true)

let abort: AbortController | null = null

const historyItems = ref<ConversationSummary[]>([])
const historyLoading = ref(false)

function formatConvTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString()
  } catch {
    return iso
  }
}

function shortCid(cid: string): string {
  const t = cid.trim()
  if (t.length <= 10) return t
  return `${t.slice(0, 8)}…`
}

function turnsToMessages(turns: ConversationTurn[]): ChatMessage[] {
  const out: ChatMessage[] = []
  for (const t of turns) {
    const uq = String(t.user_query ?? '').trim()
    out.push({
      id: uid(),
      role: 'user',
      text: uq || '（空问题）',
      details: [],
      status: 'done',
    })
    const st = t.state
    const terminal =
      st && typeof st === 'object' && st !== null && 'terminal' in st
        ? String((st as { terminal?: string }).terminal ?? '').trim()
        : ''
    const fa = String(t.final_answer ?? '').trim()
    const trace = Array.isArray(t.thinking_trace)
      ? t.thinking_trace.map((x) => String(x))
      : []
    out.push({
      id: uid(),
      role: 'assistant',
      text: fa || '（无正文回复）',
      details: trace,
      status: 'done',
      terminal: terminal || undefined,
    })
  }
  return out
}

async function refreshHistory(): Promise<void> {
  historyLoading.value = true
  try {
    historyItems.value = await fetchConversationList({ limit: 200 })
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : String(e)
    errorBanner.value = `加载历史会话失败：${msg}`
  } finally {
    historyLoading.value = false
  }
}

async function selectHistory(cid: string): Promise<void> {
  if (loading.value) return
  errorBanner.value = ''
  try {
    const data = await fetchConversationTurns(cid, { includeThinking: showTrace.value })
    conversationId.value = data.conversation_id
    messages.value = turnsToMessages(data.turns ?? [])
    await scrollToBottom()
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : String(e)
    errorBanner.value = `加载对话失败：${msg}`
  }
}

watch(showTrace, async () => {
  const cid = conversationId.value
  if (!cid || loading.value) return
  errorBanner.value = ''
  try {
    const data = await fetchConversationTurns(cid, { includeThinking: showTrace.value })
    messages.value = turnsToMessages(data.turns ?? [])
    await scrollToBottom()
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : String(e)
    errorBanner.value = `加载思考过程失败：${msg}`
  }
})

async function deleteHistory(cid: string): Promise<void> {
  if (!window.confirm('确定删除该会话？删除后不可恢复。')) return
  errorBanner.value = ''
  try {
    await deleteConversationApi(cid)
    if (conversationId.value === cid) {
      onNewChat()
    }
    await refreshHistory()
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : String(e)
    errorBanner.value = `删除失败：${msg}`
  }
}

onMounted(() => {
  void refreshHistory()
})

const canSend = computed(
  () => !loading.value && input.value.trim().length > 0,
)

function uid(): string {
  return crypto.randomUUID()
}

async function scrollToBottom() {
  await nextTick()
  const el = listRef.value
  el?.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
}

function pushDetail(assistant: ChatMessage, line: string): void {
  assistant.details = [...assistant.details, line]
}

function formatDetail(ev: ChatBiEvent): string | null {
  const kind = ev.event
  if (kind === 'step') {
    const n = ev.step != null ? String(ev.step) : '?'
    const body = String(ev.content ?? '').trim()
    if (!body) return null
    return `[步骤 ${n}]\n${body}`
  }
  if (kind === 'progress') {
    const m = String(ev.message ?? '').trim()
    return m ? `· ${m}` : null
  }
  if (kind === 'terminal') {
    return `[结束] ${String(ev.terminal ?? '')}`
  }
  if (kind === 'error') {
    return `[错误] ${String(ev.message ?? JSON.stringify(ev))}`
  }
  return null
}

function tracePreText(m: ChatMessage): string {
  if (m.details.length > 0) return m.details.join('\n\n')
  if (m.status === 'streaming') return '等待推理步骤…'
  return ''
}

function extractStepBody(details: string[], step: number): string | null {
  const prefix = `[步骤 ${step}]`
  for (const block of details) {
    if (!block.startsWith(prefix)) continue
    const body = block.slice(prefix.length).replace(/^\n+/, '').trim()
    if (body) return body
  }
  return null
}

function applyStreamEvent(assistant: ChatMessage, ev: ChatBiEvent): void {
  const kind = ev.event
  if (kind === 'step') {
    const stepNum = typeof ev.step === 'number' ? ev.step : Number(ev.step)
    const body = String(ev.content ?? '').trim()
    const line = formatDetail(ev)
    if (line) pushDetail(assistant, line)
    if (body && stepNum === 5) assistant.text = body
  } else if (kind === 'progress' || kind === 'terminal') {
    const line = formatDetail(ev)
    if (line) pushDetail(assistant, line)
    if (kind === 'terminal' && ev.terminal != null) {
      assistant.terminal = String(ev.terminal)
      if (ev.terminal === 'refuse') {
        const s1 = extractStepBody(assistant.details, 1)
        if (s1) assistant.text = s1
      }
    }
  } else if (kind === 'error') {
    const line = formatDetail(ev)
    if (line) pushDetail(assistant, line)
    assistant.text = String(ev.message ?? '未知错误')
    assistant.status = 'error'
  }
}

function finalizeAssistant(assistant: ChatMessage): void {
  if (assistant.status === 'error') return
  const trimmed = assistant.text.trim()
  if (!trimmed) {
    const fromDetails = [...assistant.details].reverse().join('\n\n')
    assistant.text =
      fromDetails.trim() ||
      '本轮未收到文本结论。可在「思考过程」中查看阶段日志。'
  }
  assistant.status = 'done'
}

async function onSend() {
  const q = input.value.trim()
  if (!q || loading.value) return

  errorBanner.value = ''
  abort?.abort()
  abort = new AbortController()

  messages.value.push({
    id: uid(),
    role: 'user',
    text: q,
    details: [],
    status: 'done',
  })
  const streamingAssistantId = uid()
  messages.value.push({
    id: streamingAssistantId,
    role: 'assistant',
    text: '',
    details: [],
    status: 'streaming',
  })
  /** 必须改 messages 里那条代理，闭包里的对象不会触发逐条重绘 */
  function currentStreamingAssistant(): ChatMessage | undefined {
    const m = messages.value.find((x) => x.id === streamingAssistantId)
    return m?.role === 'assistant' ? m : undefined
  }
  input.value = ''
  loading.value = true
  await scrollToBottom()

  const cidForRequest = conversationId.value

  try {
    await streamChatBi(q, {
      conversationId: cidForRequest,
      signal: abort.signal,
      onEvent: (ev: ChatBiEvent) => {
        const assistant = currentStreamingAssistant()
        if (!assistant) return
        if (ev.event === 'start') {
          const cid = typeof ev.conversation_id === 'string' ? ev.conversation_id.trim() : ''
          if (cid) conversationId.value = cid
          return
        }
        if (ev.event === 'end') {
          finalizeAssistant(assistant)
          return
        }
        applyStreamEvent(assistant, ev)
        if (showTrace.value && ev.event !== 'start' && ev.event !== 'end') {
          void nextTick().then(() => scrollToBottom())
        }
      },
    })
    const doneAssistant = currentStreamingAssistant()
    if (doneAssistant) finalizeAssistant(doneAssistant)
    await refreshHistory()
  } catch (e: unknown) {
    const assistant = currentStreamingAssistant()
    if (e instanceof DOMException && e.name === 'AbortError') {
      if (assistant) {
        pushDetail(assistant, '— 已取消 —')
        assistant.status = 'done'
        if (!assistant.text.trim()) assistant.text = '已取消。'
      }
      return
    }
    const msg = e instanceof Error ? e.message : String(e)
    errorBanner.value = msg
    if (assistant) {
      assistant.text = assistant.text.trim() || `请求失败：${msg}`
      assistant.status = 'error'
    }
  } finally {
    loading.value = false
    void scrollToBottom()
  }
}

function onStop() {
  abort?.abort()
}

function onNewChat() {
  if (loading.value) onStop()
  conversationId.value = null
  messages.value = []
  errorBanner.value = ''
}

async function copyCid() {
  const cid = conversationId.value
  if (!cid) return
  try {
    await navigator.clipboard.writeText(cid)
  } catch {
    errorBanner.value = '复制失败：浏览器未授权剪贴板'
  }
}

function onKeydown(e: KeyboardEvent) {
  if (e.key !== 'Enter' || e.shiftKey) return
  e.preventDefault()
  void onSend()
}
</script>

<template>
  <div class="app">
    <aside class="side">
      <div class="brand">
        <h1 class="logo">ChatBI</h1>
        <p class="tag">多轮数据分析</p>
      </div>
      <div class="meta">
        <span class="meta-label">会话 ID</span>
        <code class="cid" :title="conversationId || '尚未建立'">{{
          conversationId || '新会话（首条消息后生成）'
        }}</code>
        <div class="meta-actions">
          <button type="button" class="btn sm" :disabled="!conversationId" @click="copyCid">
            复制
          </button>
          <button type="button" class="btn sm ghost" @click="onNewChat">新会话</button>
        </div>
      </div>
      <label class="trace-toggle">
        <input v-model="showTrace" type="checkbox" />
        显示「思考过程」
      </label>
      <p class="trace-toggle-hint">关闭时不请求历史思考文本；打开后点击会话或切换开关将加载步骤记录。</p>

      <div class="history">
        <div class="history-head">
          <span class="history-title">历史会话</span>
          <button
            type="button"
            class="btn sm ghost"
            :disabled="historyLoading || loading"
            @click="refreshHistory"
          >
            刷新
          </button>
        </div>
        <div class="history-list">
          <p v-if="historyLoading && !historyItems.length" class="history-muted">加载中…</p>
          <p v-else-if="!historyItems.length" class="history-muted">暂无会话</p>
          <div
            v-for="c in historyItems"
            :key="c.conversation_id"
            class="history-item"
            :class="{ active: conversationId === c.conversation_id }"
          >
            <button
              type="button"
              class="history-item-select"
              :disabled="loading"
              @click="selectHistory(c.conversation_id)"
            >
              <span class="history-item-time">{{ formatConvTime(c.updated_at) }}</span>
              <span class="history-item-id" :title="c.conversation_id">{{ shortCid(c.conversation_id) }}</span>
            </button>
            <button
              type="button"
              class="history-item-del"
              title="删除会话"
              :disabled="loading"
              @click="deleteHistory(c.conversation_id)"
            >
              ×
            </button>
          </div>
        </div>
      </div>

      <p class="hint">
        后端 <code>{{ apiHint }}</code>
        <br />
        <code>POST /chatbi/stream</code>
      </p>
    </aside>

    <main class="main">
      <header class="top">
        <h2 class="title">对话</h2>
        <p class="subtitle">同一会话内连续提问会带上历史上下文（由服务端根据 conversation_id 加载）</p>
      </header>

      <p v-if="errorBanner" class="banner">{{ errorBanner }}</p>

      <div ref="listRef" class="list">
        <div v-if="!messages.length" class="empty">
          <p class="empty-title">开始提问</p>
          <p class="empty-desc">例如：按区域统计订单金额、上一问里最多的是哪个区域…</p>
        </div>

        <article
          v-for="m in messages"
          :key="m.id"
          class="row"
          :data-role="m.role"
        >
          <div class="avatar">{{ m.role === 'user' ? '我' : 'BI' }}</div>
          <div class="bubble-wrap">
            <div class="bubble" :data-status="m.status">
              <div class="bubble-text">{{ m.text }}</div>
              <div
                v-if="
                  m.role === 'assistant' &&
                  showTrace &&
                  (m.status === 'streaming' || m.details.length > 0)
                "
                class="trace-block"
                :data-streaming="m.status === 'streaming'"
              >
                <div class="trace-block-head">
                  <span class="trace-block-title">思考过程</span>
                  <span v-if="m.details.length" class="trace-block-count">{{ m.details.length }} 条</span>
                  <span v-if="m.status === 'streaming'" class="trace-live-badge">实时</span>
                </div>
                <pre class="trace-pre trace-pre-stream">{{ tracePreText(m) }}</pre>
              </div>
              <div v-if="m.role === 'assistant' && m.status === 'streaming'" class="typing">
                <span /><span /><span />
              </div>
              <p v-if="m.terminal && m.status === 'done'" class="term">状态：{{ m.terminal }}</p>
            </div>
          </div>
        </article>
      </div>

      <footer class="composer">
        <textarea
          v-model="input"
          class="input"
          rows="3"
          placeholder="输入业务问题…（Enter 发送，Shift+Enter 换行）"
          :disabled="loading"
          @keydown="onKeydown"
        />
        <div class="composer-actions">
          <button type="button" class="btn ghost" :disabled="!loading" @click="onStop">停止</button>
          <button type="button" class="btn primary" :disabled="!canSend" @click="onSend">
            {{ loading ? '生成中…' : '发送' }}
          </button>
        </div>
      </footer>
    </main>
  </div>
</template>

<style scoped>
.app {
  display: flex;
  min-height: 100vh;
  max-width: 1200px;
  margin: 0 auto;
}

.side {
  width: 260px;
  flex-shrink: 0;
  padding: 20px 16px;
  border-right: 1px solid var(--border);
  background: color-mix(in srgb, var(--bg) 92%, var(--border));
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 0;
}

.brand {
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border);
}

.logo {
  margin: 0;
  font-size: 1.35rem;
  font-weight: 700;
  letter-spacing: -0.03em;
}

.tag {
  margin: 4px 0 0;
  font-size: 0.8rem;
  color: var(--text-muted);
}

.meta-label {
  display: block;
  font-size: 0.72rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  margin-bottom: 6px;
}

.cid {
  display: block;
  font-size: 0.72rem;
  word-break: break-all;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--surface);
  border: 1px solid var(--border);
  line-height: 1.35;
}

.meta-actions {
  display: flex;
  gap: 8px;
  margin-top: 10px;
}

.trace-toggle {
  font-size: 0.85rem;
  color: var(--text-muted);
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
}

.trace-toggle-hint {
  margin: -8px 0 0;
  font-size: 0.72rem;
  line-height: 1.4;
  color: var(--text-muted);
}

.history {
  display: flex;
  flex-direction: column;
  gap: 8px;
  flex: 1;
  min-height: 0;
}

.history-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.history-title {
  font-size: 0.72rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
}

.history-list {
  flex: 1;
  min-height: 100px;
  max-height: 320px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 4px 4px 6px 2px;
}

.history-muted {
  margin: 0;
  font-size: 0.82rem;
  color: var(--text-muted);
}

.history-item {
  display: flex;
  align-items: stretch;
  gap: 0;
  width: 100%;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface);
  /* 禁止 overflow:hidden，否则会裁掉最后一行字形下半部分 */
  min-height: 3.5rem;
}

.history-item:hover {
  border-color: color-mix(in srgb, var(--accent) 35%, var(--border));
}

.history-item.active {
  border-color: var(--accent);
  background: color-mix(in srgb, var(--accent) 10%, var(--surface));
}

.history-item-select {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  align-items: flex-start;
  text-align: left;
  padding: 12px 10px 12px 12px;
  border: none;
  background: transparent;
  cursor: pointer;
  font: inherit;
  color: inherit;
}

.history-item-select:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.history-item-time {
  font-size: 0.72rem;
  line-height: 1.45;
  color: var(--text-muted);
}

.history-item-id {
  font-size: 0.78rem;
  line-height: 1.5;
  font-family: ui-monospace, Consolas, monospace;
  word-break: break-all;
}

.history-item-del {
  flex-shrink: 0;
  align-self: stretch;
  min-width: 36px;
  padding: 0 4px;
  border: none;
  border-left: 1px solid var(--border);
  border-radius: 0 9px 9px 0;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  font-size: 1.15rem;
  line-height: 1;
  display: flex;
  align-items: center;
  justify-content: center;
}

.history-item-del:hover:not(:disabled) {
  background: color-mix(in srgb, var(--danger) 15%, transparent);
  color: var(--danger);
}

.history-item-del:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.hint {
  margin-top: auto;
  font-size: 0.75rem;
  color: var(--text-muted);
  line-height: 1.45;
}

.main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  padding: 16px 20px 20px;
}

.top {
  flex-shrink: 0;
  margin-bottom: 8px;
}

.title {
  margin: 0;
  font-size: 1.15rem;
  font-weight: 600;
}

.subtitle {
  margin: 4px 0 0;
  font-size: 0.82rem;
  color: var(--text-muted);
}

.banner {
  margin: 0 0 10px;
  padding: 10px 12px;
  border-radius: 8px;
  background: color-mix(in srgb, var(--danger) 12%, var(--surface));
  color: var(--danger);
  font-size: 0.88rem;
}

.list {
  flex: 1;
  min-height: 200px;
  overflow-y: auto;
  padding: 8px 4px 16px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.empty {
  margin: auto;
  text-align: center;
  padding: 48px 24px;
  max-width: 360px;
}

.empty-title {
  margin: 0 0 8px;
  font-weight: 600;
  font-size: 1.05rem;
}

.empty-desc {
  margin: 0;
  font-size: 0.9rem;
  color: var(--text-muted);
  line-height: 1.5;
}

.row {
  display: flex;
  gap: 12px;
  align-items: flex-end;
}

.row[data-role='user'] {
  flex-direction: row-reverse;
}

.avatar {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 0.75rem;
  font-weight: 700;
  background: var(--border);
  color: var(--text-muted);
}

.row[data-role='assistant'] .avatar {
  background: color-mix(in srgb, var(--accent) 22%, var(--surface));
  color: var(--accent);
}

.bubble-wrap {
  max-width: min(92%, 720px);
}

.row[data-role='user'] .bubble-wrap {
  text-align: right;
}

.bubble {
  display: inline-block;
  text-align: left;
  padding: 12px 14px;
  border-radius: 14px;
  border: 1px solid var(--border);
  background: var(--surface);
  box-shadow: 0 1px 2px color-mix(in srgb, var(--text) 4%, transparent);
}

.row[data-role='user'] .bubble {
  background: color-mix(in srgb, var(--accent) 14%, var(--surface));
  border-color: color-mix(in srgb, var(--accent) 28%, var(--border));
}

.bubble[data-status='error'] {
  border-color: var(--danger);
}

.bubble-text {
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 0.95rem;
  line-height: 1.55;
}

.typing {
  display: flex;
  gap: 4px;
  margin-top: 10px;
}

.typing span {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--text-muted);
  animation: bounce 1.2s infinite ease-in-out;
}

.typing span:nth-child(2) {
  animation-delay: 0.15s;
}
.typing span:nth-child(3) {
  animation-delay: 0.3s;
}

@keyframes bounce {
  0%,
  80%,
  100% {
    opacity: 0.35;
    transform: translateY(0);
  }
  40% {
    opacity: 1;
    transform: translateY(-4px);
  }
}

.trace-block {
  margin-top: 12px;
  font-size: 0.82rem;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: color-mix(in srgb, var(--surface) 85%, var(--border));
  overflow: hidden;
}

.trace-block[data-streaming='true'] {
  border-color: color-mix(in srgb, var(--accent) 45%, var(--border));
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--accent) 12%, transparent);
}

.trace-block-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 12px;
  border-bottom: 1px solid var(--border);
  background: color-mix(in srgb, var(--surface) 92%, var(--border));
}

.trace-block-title {
  font-weight: 600;
  color: var(--text);
}

.trace-block-count {
  font-size: 0.75rem;
  color: var(--text-muted);
}

.trace-live-badge {
  margin-left: auto;
  font-size: 0.68rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  padding: 3px 8px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--accent) 18%, var(--surface));
  color: var(--accent);
  animation: pulse-soft 1.4s ease-in-out infinite;
}

@keyframes pulse-soft {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.55;
  }
}

.trace-pre {
  margin: 0;
  padding: 10px 12px;
  border-radius: 0;
  background: color-mix(in srgb, var(--surface) 70%, var(--border));
  font-family: ui-monospace, Consolas, monospace;
  font-size: 0.78rem;
  line-height: 1.45;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 240px;
  overflow-y: auto;
}

.trace-pre-stream {
  max-height: min(50vh, 320px);
  scroll-behavior: smooth;
}

.trace-block[data-streaming='true'] .trace-pre-stream {
  max-height: min(55vh, 380px);
}

.term {
  margin: 10px 0 0;
  font-size: 0.75rem;
  color: var(--text-muted);
}

.composer {
  flex-shrink: 0;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}

.input {
  width: 100%;
  resize: vertical;
  min-height: 88px;
  max-height: 200px;
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
  font: inherit;
  font-size: 0.95rem;
}

.input:focus {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}

.input:disabled {
  opacity: 0.65;
}

.composer-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 10px;
}

.btn {
  cursor: pointer;
  border-radius: 10px;
  padding: 10px 18px;
  font: inherit;
  font-weight: 500;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
}

.btn.sm {
  padding: 6px 12px;
  font-size: 0.82rem;
  border-radius: 8px;
}

.btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.btn.primary {
  background: var(--accent);
  border-color: transparent;
  color: #fff;
}

.btn.ghost {
  background: transparent;
}

@media (max-width: 720px) {
  .app {
    flex-direction: column;
  }
  .side {
    width: 100%;
    border-right: none;
    border-bottom: 1px solid var(--border);
  }
  .hint {
    margin-top: 0;
  }
}
</style>
