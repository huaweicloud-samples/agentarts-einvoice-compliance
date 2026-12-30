<script setup lang="ts">
import { computed } from 'vue'
import type { AuditEvent, InvoiceDetail, RuntimeInfo, WorkflowGraph } from '../types/invoice'
import { locale, t } from '../i18n'

const props = defineProps<{
  active: InvoiceDetail | null
  currentNode: string
  completedNodes: string[]
  running: boolean
  runtime: RuntimeInfo | null
  events?: AuditEvent[]
  graph?: WorkflowGraph | null
  threadId?: string
}>()

interface ArchNode {
  key: string
  label: string
  subtitle: string
  env: 'local' | 'online'
  envLabel: string
  detail: string
  state: 'idle' | 'active' | 'done' | 'paused' | 'blocked'
}

function resolveNodeState(key: string): ArchNode['state'] {
  const auditSteps = props.active?.audit_events?.map((e) => e.step) || []
  if (props.currentNode === key) {
    if (key === 'human_review' && props.active?.status === 'awaiting_review') {
      return 'paused'
    }
    return 'active'
  }
  if (key === 'validate_compliance' && props.active?.status === 'blocked') {
    return 'blocked'
  }
  if (props.completedNodes.includes(key) || auditSteps.includes(key)) {
    return 'done'
  }
  return 'idle'
}

const obsIsOnline = computed(() => Boolean(props.runtime?.obs_enabled))
const gatewayIsOnline = computed(() => Boolean(props.runtime?.gateway_active))
const dbIsOnline = computed(() => props.runtime?.db_mode === 'online')
const runtimeIsOnline = computed(() => dbIsOnline.value)
const ocrIsOnline = computed(() => {
  const url = props.runtime?.vision_base_url || ''
  return url.length > 0 && !url.includes('127.0.0.1') && !url.includes('localhost')
})

const archNodes = computed<ArchNode[]>(() => {
  const envOnline = 'online' as const
  const envLocal = 'local' as const
  const envLabel = (online: boolean) => (online ? t('env.online') : t('env.local'))
  return [
    {
      key: 'upload_and_archive',
      label: t('node.archive'),
      subtitle: obsIsOnline.value ? t('nodeSub.obs') : t('nodeSub.localStorage'),
      env: obsIsOnline.value ? envOnline : envLocal,
      envLabel: envLabel(obsIsOnline.value),
      detail: obsIsOnline.value
        ? props.runtime?.obs_bucket || t('nodeDetail.obsBucket')
        : 'storage/uploads',
      state: resolveNodeState('upload_and_archive'),
    },
    {
      key: 'multimodal_ocr',
      label: t('node.multimodal_ocr'),
      subtitle: props.runtime?.vision_model || 'Vision LLM',
      env: ocrIsOnline.value ? envOnline : envLocal,
      envLabel: envLabel(ocrIsOnline.value),
      detail: ocrIsOnline.value ? t('nodeSub.maas') : t('nodeSub.localLlm'),
      state: resolveNodeState('multimodal_ocr'),
    },
    {
      key: 'human_review',
      label: t('node.human_review'),
      subtitle: runtimeIsOnline.value ? t('nodeSub.runtimeHitl') : t('nodeSub.langgraphInterrupt'),
      env: runtimeIsOnline.value ? envOnline : envLocal,
      envLabel: envLabel(runtimeIsOnline.value),
      detail: runtimeIsOnline.value ? t('nodeSub.agentRuntime') : t('nodeDetail.hitl'),
      state: resolveNodeState('human_review'),
    },
    {
      key: 'validate_compliance',
      label: t('node.validate_compliance'),
      subtitle: t('nodeSub.r01r05'),
      env: runtimeIsOnline.value ? envOnline : envLocal,
      envLabel: envLabel(runtimeIsOnline.value),
      detail:
        props.active?.validation_result?.execution_env ||
        (runtimeIsOnline.value ? t('nodeSub.agentRuntime') : t('nodeSub.agentRuntimeLower')),
      state: resolveNodeState('validate_compliance'),
    },
    {
      key: 'submit_to_tax',
      label: t('node.submit_to_tax'),
      subtitle: gatewayIsOnline.value
        ? t('nodeSub.mcpGateway')
        : runtimeIsOnline.value
          ? t('nodeSub.cloudMockTax')
          : t('nodeSub.directMockTax'),
      env: gatewayIsOnline.value || runtimeIsOnline.value ? envOnline : envLocal,
      envLabel: envLabel(gatewayIsOnline.value || runtimeIsOnline.value),
      detail: gatewayIsOnline.value
        ? props.runtime?.region || t('nodeDetail.cloudGateway')
        : runtimeIsOnline.value
          ? t('nodeDetail.cloudMockTax')
          : '127.0.0.1:8005',
      state: resolveNodeState('submit_to_tax'),
    },
    {
      key: 'persist_audit',
      label: t('node.persist_audit'),
      subtitle: obsIsOnline.value ? t('nodeSub.obs') : t('nodeSub.localStorage'),
      env: obsIsOnline.value ? envOnline : envLocal,
      envLabel: envLabel(obsIsOnline.value),
      detail: obsIsOnline.value
        ? props.runtime?.obs_bucket || t('nodeDetail.obsBucket')
        : 'storage/reports',
      state: resolveNodeState('persist_audit'),
    },
  ]
})

const onlineNodeCount = computed(() => archNodes.value.filter((n) => n.env === 'online').length)
const localNodeCount = computed(() => archNodes.value.filter((n) => n.env === 'local').length)

const mainNodes = computed(() => archNodes.value.filter((n) => n.key !== 'human_review'))
const humanReviewNode = computed(
  () => archNodes.value.find((n) => n.key === 'human_review') as ArchNode
)

const conditionalEdges = computed(() =>
  (props.graph?.edges || []).filter((e) => e.conditional && e.condition)
)

const humanBranchActive = computed(
  () =>
    props.currentNode === 'human_review' ||
    props.active?.status === 'awaiting_review' ||
    props.completedNodes.includes('human_review')
)
const blockedBypassActive = computed(
  () =>
    props.active?.status === 'blocked' ||
    props.active?.validation_result?.passed === false
)

const entryTarget = computed(
  () =>
    props.graph?.edges.find((e) => e.source === props.graph?.entry)?.target ||
    'upload_and_archive'
)
const exitSource = computed(
  () =>
    props.graph?.edges.find((e) => e.target === props.graph?.finish)?.source ||
    'persist_audit'
)

const traceEvents = computed(() => {
  const events = props.events ?? props.active?.audit_events ?? []
  return events.slice().reverse().slice(0, 12)
})

function nodeBorderClass(state: ArchNode['state'], env: 'local' | 'online') {
  if (state === 'active') return 'border-indigo-500 bg-indigo-50 ring-2 ring-indigo-200'
  if (state === 'paused') return 'border-amber-400 bg-amber-50 ring-2 ring-amber-200'
  if (state === 'blocked') return 'border-rose-400 bg-rose-50'
  if (state === 'done') return 'border-emerald-300 bg-emerald-50/60'
  return env === 'online'
    ? 'border-sky-200 bg-sky-50/40'
    : 'border-slate-200 bg-slate-50/60'
}

function stateDotClass(state: ArchNode['state']) {
  if (state === 'active') return 'bg-indigo-500 animate-ping'
  if (state === 'paused') return 'bg-amber-500'
  if (state === 'blocked') return 'bg-rose-500'
  if (state === 'done') return 'bg-emerald-500'
  return 'bg-slate-300'
}

function envBadgeClass(env: 'local' | 'online') {
  return env === 'online'
    ? 'bg-sky-100 text-sky-800 border-sky-200'
    : 'bg-slate-200/80 text-slate-700 border-slate-300'
}

function eventStatusBadge(status: string) {
  if (status === 'ok') return 'bg-emerald-100 text-emerald-700'
  if (status === 'error') return 'bg-rose-100 text-rose-700'
  if (status === 'paused' || status === 'warning') return 'bg-amber-100 text-amber-800'
  return 'bg-slate-100 text-slate-600'
}

function formatTime(iso: string) {
  if (!iso) return ''
  try {
    return new Date(iso).toLocaleTimeString(locale.value === 'zh' ? 'zh-CN' : 'en-US', {
      hour12: false,
    })
  } catch {
    return ''
  }
}
</script>

<template>
  <section class="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
    <!-- Header -->
    <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
      <div class="flex items-center gap-2.5">
        <span
          class="inline-flex h-2.5 w-2.5 rounded-full"
          :class="running ? 'bg-indigo-500 animate-pulse' : 'bg-emerald-500'"
        ></span>
        <div>
          <h2 class="text-sm font-semibold text-slate-900">
            {{ t('arch.title') }}
          </h2>
          <p class="text-[11px] text-slate-500">
            LangGraph StateGraph · {{ graph?.checkpointer || 'AsyncPostgresSaver' }} ·
            {{ dbIsOnline ? t('arch.rdsOnline') : t('arch.pgLocal') }}
            <span v-if="runtime?.region"> · {{ t('arch.region') }}: {{ runtime.region }}</span>
          </p>
        </div>
      </div>

      <!-- Legend -->
      <div class="flex flex-wrap items-center gap-2 text-[11px]">
        <span class="inline-flex items-center gap-1.5 rounded-full border border-slate-300 bg-slate-100 px-2.5 py-0.5 font-medium text-slate-700">
          <span class="h-1.5 w-1.5 rounded-full bg-slate-500"></span>
          {{ t('arch.legendLocal') }} · {{ localNodeCount }}
        </span>
        <span class="inline-flex items-center gap-1.5 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 font-medium text-sky-800">
          <span class="h-1.5 w-1.5 rounded-full bg-sky-500"></span>
          {{ t('arch.legendOnline') }} · {{ onlineNodeCount }}
        </span>
        <span
          v-if="running"
          class="inline-flex items-center gap-1 rounded-full bg-indigo-100 px-2.5 py-0.5 font-semibold text-indigo-700"
        >
          {{ t('arch.running') }}
        </span>
      </div>
    </div>

    <!-- LangGraph StateGraph Topology -->
    <div class="rounded-lg border border-indigo-100 bg-indigo-50/30 p-3">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2 text-[11px]">
          <span class="rounded-md bg-indigo-600 px-2 py-0.5 font-semibold text-white">
            {{ graph?.engine || 'LangGraph StateGraph' }}
          </span>
          <span class="font-mono text-slate-600">
            entry: START → {{ entryTarget }} · exit: {{ exitSource }} → END
          </span>
          <span
            v-if="graph?.checkpointer"
            class="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-slate-600"
          >
            Checkpointer: {{ graph.checkpointer }}
          </span>
          <span
            v-if="threadId"
            class="rounded-full border border-slate-200 bg-white px-2 py-0.5 font-mono text-slate-500"
          >
            thread_id: {{ threadId }}
          </span>
        </div>
        <span class="text-[10px] text-slate-500">
          interrupt/resume: <code class="font-mono">{{ graph?.interrupt_node || 'human_review' }}</code>
        </span>
      </div>

      <!-- Main linear path -->
      <div class="grid gap-2 md:grid-cols-3 xl:grid-cols-5">
        <div
          v-for="(node, idx) in mainNodes"
          :key="node.key"
          class="relative flex flex-col justify-between rounded-lg border p-3 transition"
          :class="nodeBorderClass(node.state, node.env)"
        >
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-1.5">
              <span class="relative flex h-2 w-2">
                <span
                  class="inline-flex h-2 w-2 rounded-full"
                  :class="stateDotClass(node.state)"
                ></span>
              </span>
              <span class="text-xs font-semibold text-slate-900">{{ node.label }}</span>
            </div>
            <span
              class="shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold leading-none"
              :class="envBadgeClass(node.env)"
            >
              {{ node.envLabel }}
            </span>
          </div>

          <div class="mt-2 space-y-0.5">
            <p class="truncate text-[11px] font-medium text-slate-700">{{ node.subtitle }}</p>
            <p class="truncate font-mono text-[10px] text-slate-500">{{ node.detail }}</p>
          </div>

          <!-- LangGraph node key -->
          <p class="mt-1 truncate font-mono text-[9px] text-slate-400">
            node: {{ node.key }}
          </p>

          <!-- Arrow connector on desktop -->
          <span
            v-if="idx < mainNodes.length - 1"
            class="pointer-events-none hidden text-slate-300 xl:block xl:absolute xl:-right-2.5 xl:top-1/2 xl:-translate-y-1/2 xl:z-10"
          >
            →
          </span>
        </div>
      </div>

      <!-- Conditional branch off the main path -->
      <div class="mt-3 grid gap-2 md:grid-cols-2">
        <div
          class="flex items-center gap-2 rounded-lg border border-dashed p-2.5 text-[11px] transition"
          :class="
            humanBranchActive
              ? 'border-amber-400 bg-amber-50 text-amber-900'
              : 'border-slate-300 bg-white/70 text-slate-600'
          "
        >
          <span class="shrink-0 font-mono text-[10px] text-slate-400">↳ conditional</span>
          <span
            class="inline-flex h-2 w-2 shrink-0 rounded-full"
            :class="stateDotClass(humanReviewNode.state)"
          ></span>
          <span class="shrink-0 font-semibold text-slate-900">{{ humanReviewNode.label }}</span>
          <span class="font-mono text-[10px]">multimodal_ocr → human_review</span>
          <span class="text-slate-500">· {{ t('arch.humanBranch') }}</span>
          <span
            class="ml-auto shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold"
            :class="envBadgeClass(humanReviewNode.env)"
          >
            {{ humanReviewNode.envLabel }} · {{ humanReviewNode.state }}
          </span>
        </div>
        <div
          class="flex items-center gap-2 rounded-lg border border-dashed p-2.5 text-[11px] transition"
          :class="
            blockedBypassActive
              ? 'border-rose-400 bg-rose-50 text-rose-900'
              : 'border-slate-300 bg-white/70 text-slate-600'
          "
        >
          <span class="shrink-0 font-mono text-[10px] text-slate-400">↳ conditional</span>
          <span class="font-mono">validate_compliance → persist_audit</span>
          <span class="text-slate-500">· {{ t('arch.blockedBranch') }}</span>
        </div>
      </div>

      <!-- Live conditional routing table from compiled graph API -->
      <div v-if="conditionalEdges.length" class="mt-3 flex flex-wrap gap-1.5">
        <span
          v-for="edge in conditionalEdges"
          :key="`${edge.source}->${edge.target}`"
          class="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-white px-2 py-0.5 font-mono text-[10px] text-indigo-800"
        >
          {{ edge.source }} → {{ edge.target }}
          <span class="font-sans text-slate-500">({{ edge.condition }})</span>
        </span>
      </div>
    </div>

    <!-- Real-time Request Trace -->
    <div class="mt-4 rounded-lg border border-slate-200 bg-slate-50/70 p-3">
      <div class="mb-2 flex items-center justify-between">
        <h3 class="text-xs font-semibold text-slate-700">
          {{ t('arch.traceTitle') }}
          <span v-if="active" class="ml-1 font-mono font-normal text-slate-500">
            ({{ active.id }})
          </span>
        </h3>
        <span class="text-[10px] text-slate-400">
          {{ t('arch.traceCount', { count: traceEvents.length }) }}
        </span>
      </div>

      <div v-if="traceEvents.length === 0" class="py-3 text-center text-xs text-slate-400">
        {{ running ? t('arch.traceEmptyRunning') : t('arch.traceEmptyIdle') }}
      </div>

      <ol v-else class="space-y-1.5">
        <li
          v-for="ev in traceEvents"
          :key="ev.id"
          class="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200/80 bg-white px-2.5 py-1.5 text-[11px]"
        >
          <div class="flex min-w-0 items-center gap-2">
            <span
              class="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase"
              :class="eventStatusBadge(ev.status)"
            >
              {{ ev.status }}
            </span>
            <span class="shrink-0 font-mono font-semibold text-slate-800">{{ ev.step }}</span>
            <span class="truncate text-slate-600">{{ ev.summary }}</span>
          </div>
          <span class="shrink-0 font-mono text-[10px] text-slate-400">
            {{ ev.actor }} · {{ formatTime(ev.created_at) }}
          </span>
        </li>
      </ol>
    </div>
  </section>
</template>
