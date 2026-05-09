<script setup lang="ts">
import { ref, nextTick } from 'vue'
import type { ChatBiEvent } from './api/chatbi'
import { apiUrl, runChatBiSync, streamChatBi } from './api/chatbi'

type Line = { tag: string; title: string; body: string }

const apiHint = apiUrl('')
const query = ref('asin为B003GHI001和asin为B003GHI002的物流费用谁多')
const loading = ref(false)
const lines = ref<Line[]>([])
const errorMsg = ref('')
const timelineRef = ref<HTMLElement | null>(null)

let abort: AbortController | null = null

function pushLine(tag: string, title: string, body: string) {
  lines.value.push({ tag, title, body })
  void nextTick(() => {
    const root = timelineRef.value
    const last = root?.lastElementChild
    last?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  })
}

function summarizeEvent(ev: ChatBiEvent): Line | null {
  const kind = ev.event
  if (kind === 'start') return { tag: 'start', title: '开始', body: String(ev.query ?? '') }
  if (kind === 'end') return { tag: 'end', title: '结束', body: '本轮推送已完成。' }
  if (kind === 'error')
    return { tag: 'error', title: '错误', body: String(ev.message ?? JSON.stringify(ev)) }
  if (kind === 'progress')
    return { tag: 'progress', title: '进度', body: String(ev.message ?? '') }
  if (kind === 'terminal')
    return { tag: 'terminal', title: '状态', body: String(ev.terminal ?? '') }
  if (kind === 'step')
    return {
      tag: 'step',
      title: `步骤 ${ev.step ?? '?'}`,
      body: String(ev.content ?? ''),
    }
  return { tag: 'misc', title: String(kind ?? 'event'), body: JSON.stringify(ev) }
}

async function onStream() {
  errorMsg.value = ''
  abort?.abort()
  abort = new AbortController()
  loading.value = true
  lines.value = []
  try {
    await streamChatBi(query.value.trim(), {
      signal: abort.signal,
      onEvent: (ev) => {
        const row = summarizeEvent(ev)
        if (row) pushLine(row.tag, row.title, row.body)
      },
    })
  } catch (e: unknown) {
    if (e instanceof DOMException && e.name === 'AbortError') {
      pushLine('abort', '已取消', '')
      return
    }
    errorMsg.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

async function onSync() {
  errorMsg.value = ''
  loading.value = true
  lines.value = []
  try {
    const data = await runChatBiSync(query.value.trim())
    pushLine('sync', '一次性结果', JSON.stringify(data, null, 2))
    const fa = data.final_answer
    if (typeof fa === 'string' && fa.trim())
      pushLine('answer', 'final_answer', fa.trim())
  } catch (e: unknown) {
    errorMsg.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

function onStop() {
  abort?.abort()
}
</script>

<template>
  <div class="layout">
    <header class="header">
      <h1 class="title">ChatBI</h1>
      <p class="subtitle">
        对接后端 <code>{{ apiHint }}</code> · 流式 <code>POST /chatbi/stream</code>
      </p>
    </header>

    <section class="panel">
      <label class="label" for="q">自然语言问题</label>
      <textarea id="q" v-model="query" class="textarea" rows="4" placeholder="输入业务问题…" />

      <div class="actions">
        <button type="button" class="btn primary" :disabled="loading || !query.trim()" @click="onStream">
          {{ loading ? '处理中…' : '流式提问' }}
        </button>
        <button type="button" class="btn" :disabled="loading || !query.trim()" @click="onSync">
          一次性结果
        </button>
        <button type="button" class="btn ghost" :disabled="!loading" @click="onStop">取消</button>
      </div>

      <p v-if="errorMsg" class="error">{{ errorMsg }}</p>
    </section>

    <section class="timeline-wrap">
      <h2 class="h2">事件时间线</h2>
      <div ref="timelineRef" class="timeline">
        <p v-if="!lines.length" class="empty">提交问题后，此处显示 SSE 推送的阶段事件。</p>
        <article v-for="(ln, i) in lines" :key="i" class="card" :data-tag="ln.tag">
          <header class="card-h">{{ ln.title }}</header>
          <pre class="card-body">{{ ln.body }}</pre>
        </article>
      </div>
    </section>
  </div>
</template>

<style scoped>
.layout {
  max-width: 880px;
  margin: 0 auto;
  padding: 24px 20px 48px;
  text-align: left;
}

.header {
  margin-bottom: 24px;
}

.title {
  margin: 0 0 8px;
  font-size: 1.75rem;
  font-weight: 600;
  letter-spacing: -0.02em;
}

.subtitle {
  margin: 0;
  font-size: 0.95rem;
  opacity: 0.85;
}

.subtitle code {
  font-size: 0.85em;
}

.panel {
  margin-bottom: 28px;
}

.label {
  display: block;
  font-size: 0.85rem;
  margin-bottom: 8px;
  font-weight: 500;
}

.textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 12px 14px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
  font: inherit;
  resize: vertical;
  min-height: 120px;
}

.textarea:focus {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 14px;
}

.btn {
  cursor: pointer;
  border-radius: 8px;
  padding: 10px 18px;
  font: inherit;
  font-weight: 500;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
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

.error {
  margin-top: 12px;
  color: var(--danger);
  font-size: 0.9rem;
}

.h2 {
  margin: 0 0 12px;
  font-size: 1.1rem;
  font-weight: 600;
}

.timeline-wrap {
  border-top: 1px solid var(--border);
  padding-top: 20px;
}

.timeline {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.empty {
  margin: 0;
  opacity: 0.65;
  font-size: 0.95rem;
}

.card {
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface);
  overflow: hidden;
}

.card[data-tag='error'] {
  border-color: var(--danger);
}

.card-h {
  padding: 8px 12px;
  font-size: 0.8rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  background: color-mix(in srgb, var(--surface) 85%, var(--border));
}

.card-body {
  margin: 0;
  padding: 12px 14px;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: ui-monospace, Consolas, monospace;
  font-size: 0.82rem;
  line-height: 1.45;
}
</style>
