<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import ArchitectureTraceCard from './components/ArchitectureTraceCard.vue'
import type {
  AuditEvent,
  InvoiceDetail,
  RuntimeInfo,
  SampleInvoice,
  WorkflowGraph,
} from './types/invoice'

const samples = ref<SampleInvoice[]>([])
const invoices = ref<InvoiceDetail[]>([])
const active = ref<InvoiceDetail | null>(null)
const currentNode = ref<string>('')
const completedNodes = ref<string[]>([])
const statusMessage = ref<string>('')
const running = ref(false)
const errorBanner = ref('')
const reviewFields = ref<Record<string, any>>({})
const reviewNote = ref('')
const lowConfFields = ref<string[]>([])
const isDragging = ref(false)
const showImageModal = ref(false)
const selectedSubIndex = ref(0)
const confirmedSubIndices = ref<number[]>([])
const editedSubInvoices = ref<Record<number, Record<string, any>>>({})
const runtime = ref<RuntimeInfo | null>(null)
const workflowGraph = ref<WorkflowGraph | null>(null)
const traceEvents = ref<AuditEvent[]>([])
let liveEventSeq = 0
let runtimeTimer: number | undefined

function appendLiveEvent(
  step: string,
  status: string,
  summary: string,
  actor = 'workflow',
  payload?: Record<string, any> | null
) {
  liveEventSeq += 1
  traceEvents.value = [
    ...traceEvents.value,
    {
      id: -liveEventSeq,
      step,
      actor,
      status,
      summary,
      payload: payload ?? null,
      created_at: new Date().toISOString(),
    },
  ]
}

async function fetchRuntime() {
  try {
    const res = await fetch('/api/health')
    if (res.ok) runtime.value = (await res.json()) as RuntimeInfo
  } catch {
    // keep last known runtime info
  }
}

async function fetchWorkflowGraph() {
  try {
    const res = await fetch('/api/workflow/graph')
    if (res.ok) workflowGraph.value = (await res.json()) as WorkflowGraph
  } catch {
    // keep last known graph topology
  }
}

const exampleSample = computed(() => samples.value[0] ?? null)
const detectedInvoices = computed(() => active.value?.ocr_result?.invoices || [])
const isMultiInvoice = computed(() => detectedInvoices.value.length > 1)
const allSubConfirmed = computed(
  () =>
    !isMultiInvoice.value ||
    detectedInvoices.value.every((_, i) => confirmedSubIndices.value.includes(i))
)

function selectSubInvoice(idx: number) {
  if (isMultiInvoice.value) {
    editedSubInvoices.value[selectedSubIndex.value] = { ...reviewFields.value }
  }
  selectedSubIndex.value = idx
  const saved = editedSubInvoices.value[idx]
  const sub = detectedInvoices.value[idx]
  reviewFields.value = saved ? { ...saved } : { ...(sub?.fields || {}) }
}

function confirmCurrentSubOrSubmit() {
  if (!isMultiInvoice.value) {
    submitHumanReview()
    return
  }
  editedSubInvoices.value[selectedSubIndex.value] = { ...reviewFields.value }
  if (!confirmedSubIndices.value.includes(selectedSubIndex.value)) {
    confirmedSubIndices.value.push(selectedSubIndex.value)
  }
  const nextUnconfirmed = detectedInvoices.value.findIndex(
    (_, i) => !confirmedSubIndices.value.includes(i)
  )
  if (nextUnconfirmed !== -1) {
    selectSubInvoice(nextUnconfirmed)
    return
  }
  // All sub-invoices confirmed — submit using primary (first) edited invoice fields
  const firstFields = editedSubInvoices.value[0] || reviewFields.value
  reviewFields.value = { ...firstFields }
  reviewNote.value =
    reviewNote.value ||
    `Confirmed all ${detectedInvoices.value.length} invoices in document`
  submitHumanReview()
}

const STAGES = [
  { key: 'upload_and_archive', label: 'Archive' },
  { key: 'multimodal_ocr', label: 'Multimodal OCR' },
  { key: 'human_review', label: 'Human Review' },
  { key: 'validate_compliance', label: 'Rule Validation' },
  { key: 'submit_to_tax', label: 'Tax UIN' },
]

const COUNTRY_LABELS: Record<string, string> = {
  MY: 'MY · Malaysia (MyInvois)',
  SG: 'SG · Singapore (InvoiceNow)',
  VN: 'VN · Vietnam (Hóa đơn điện tử)',
}

const failedFieldKeys = computed<Set<string>>(() => {
  const keys = new Set<string>()
  const rules = active.value?.validation_result?.rules || []
  for (const r of rules) {
    if (r.passed) continue
    const msg = r.message || ''
    if (r.code === 'R01') {
      for (const f of visibleFields.value) {
        if (f.required && (reviewFields.value[f.key] == null || String(reviewFields.value[f.key]).trim() === '')) {
          keys.add(f.key)
        }
      }
    } else if (r.code === 'R02') {
      if (msg.includes('supplier_tin') || msg.includes('MST') || msg.includes('UEN') || msg.includes('Tax ID')) {
        keys.add('supplier_tin')
      }
      if (msg.includes('gst_no') || msg.includes('GST')) {
        keys.add('gst_no')
      }
    } else if (r.code === 'R03') {
      keys.add('subtotal')
      keys.add('tax_amount')
      keys.add('total_amount')
    } else if (r.code === 'R04') {
      keys.add('tax_amount')
      keys.add('subtotal')
    } else if (r.code === 'R05') {
      keys.add('invoice_number')
    }
  }
  return keys
})

const activeCountry = computed(() => {
  const code = String(reviewFields.value?.country || active.value?.ocr_result?.fields?.country || 'MY').toUpperCase()
  return ['MY', 'SG', 'VN'].includes(code) ? code : 'MY'
})

const visibleFields = computed<
  Array<{ key: string; label: string; required?: boolean; hint?: string }>
>(() => {
  const common: Array<{ key: string; label: string; required?: boolean; hint?: string }> = [
    { key: 'country', label: 'Country', required: true },
    { key: 'invoice_number', label: 'Invoice Number', required: true },
    { key: 'issue_date', label: 'Issue Date', required: true },
    { key: 'supplier_name', label: 'Supplier Name', required: true },
  ]
  if (activeCountry.value === 'VN') {
    common.push(
      { key: 'supplier_tin', label: 'Supplier MST (Mã số thuế)', required: true },
      { key: 'invoice_template', label: 'Form Symbol (Mẫu số)', required: false, hint: 'Mandatory for standard VN e-invoices' },
      { key: 'invoice_symbol', label: 'Invoice Symbol (Ký hiệu)', required: false, hint: 'Mandatory for standard VN e-invoices' },
      { key: 'tax_authority_code', label: 'Tax Authority Code', required: false, hint: 'Only required if invoice needs GDT authentication code' }
    )
  } else if (activeCountry.value === 'SG') {
    common.push(
      { key: 'supplier_tin', label: 'Supplier UEN', required: true },
      { key: 'gst_no', label: 'GST Reg No. (GSTN)', required: false, hint: 'Required only if GST-registered' },
      { key: 'peppol_id', label: 'Peppol ID (0195:SGUEN)', required: false, hint: 'Required for InvoiceNow network routing' }
    )
  } else {
    common.push(
      { key: 'supplier_tin', label: 'Supplier TIN', required: true },
      { key: 'gst_no', label: 'SST Reg No.', required: false, hint: 'Required only if SST-registered' },
      { key: 'msic_code', label: 'MSIC Code', required: false, hint: 'Mandatory for MyInvois API submission' }
    )
  }
  return [
    ...common,
    { key: 'buyer_name', label: 'Buyer Name', required: true },
    {
      key: 'buyer_tin',
      label:
        activeCountry.value === 'VN'
          ? 'Buyer MST'
          : activeCountry.value === 'SG'
            ? 'Buyer UEN'
            : 'Buyer TIN',
      required: false,
      hint:
        activeCountry.value === 'VN'
          ? 'Required for B2B buyers; optional for retail/B2C'
          : activeCountry.value === 'SG'
            ? 'B2C buyers without UEN may use NA'
            : 'B2C buyers may use default EI00000000010',
    },
    { key: 'currency', label: 'Currency', required: true },
    { key: 'subtotal', label: 'Subtotal', required: true },
    { key: 'tax_amount', label: 'Tax Amount', required: true },
    { key: 'total_amount', label: 'Total Amount', required: true },
  ]
})

const previewUrl = computed(() =>
  active.value ? `/api/invoices/${active.value.id}/file` : ''
)

const isPdf = computed(() =>
  active.value?.content_type === 'application/pdf' ||
  active.value?.filename.toLowerCase().endsWith('.pdf')
)

async function loadInitial() {
  try {
    const [sRes, iRes] = await Promise.all([
      fetch('/api/samples'),
      fetch('/api/invoices'),
    ])
    if (sRes.ok) samples.value = await sRes.json()
    if (iRes.ok) invoices.value = await iRes.json()
  } catch (e: any) {
    errorBanner.value = `Failed to connect to backend API: ${e?.message || e}`
  }
}

async function refreshList() {
  const res = await fetch('/api/invoices')
  if (res.ok) invoices.value = await res.json()
}

async function selectInvoice(id: string) {
  const res = await fetch(`/api/invoices/${id}`)
  if (res.ok) {
    const data: InvoiceDetail = await res.json()
    active.value = data
    reviewFields.value = { ...(data.ocr_result?.fields || {}) }
    traceEvents.value = data.audit_events || []
  }
}

const STAGE_MESSAGES: Record<string, string> = {
  upload_and_archive: 'Uploading & archiving invoice document...',
  multimodal_ocr: 'Extracting structured fields with multimodal vision LLM...',
  human_review: 'Paused: waiting for human confirmation of low-confidence fields.',
  validate_compliance: 'Running R01–R05 compliance rules in Agent Runtime...',
  submit_to_tax: 'Submitting compliant invoice to tax authority...',
  persist_audit: 'Saving compliance report & audit trail...',
}

const NEXT_STAGE: Record<string, string> = {
  upload_and_archive: 'multimodal_ocr',
  human_review: 'validate_compliance',
  validate_compliance: 'submit_to_tax',
  submit_to_tax: 'persist_audit',
}

async function uploadAndRun(formData: FormData) {
  errorBanner.value = ''
  running.value = true
  currentNode.value = 'upload_and_archive'
  completedNodes.value = []
  confirmedSubIndices.value = []
  editedSubInvoices.value = {}
  selectedSubIndex.value = 0
  statusMessage.value = STAGE_MESSAGES.upload_and_archive
  lowConfFields.value = []
  traceEvents.value = []
  void fetchRuntime()
  try {
    const res = await fetch('/api/invoices/upload', { method: 'POST', body: formData })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }))
      throw new Error(err.detail || 'Upload failed')
    }
    const created: InvoiceDetail = await res.json()
    active.value = created
    await consumeSse(`/api/invoices/${created.id}/run`, { method: 'POST' })
    await refreshList()
  } catch (e: any) {
    errorBanner.value = e?.message || String(e)
  } finally {
    running.value = false
  }
}

async function consumeSse(url: string, init: RequestInit) {
  const res = await fetch(url, init)
  if (!res.ok || !res.body) {
    throw new Error(`Stream request failed: ${res.status} ${res.statusText}`)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split('\n\n')
    buffer = parts.pop() || ''

    for (const part of parts) {
      const lines = part.split('\n')
      const eventLine = lines.find((l) => l.startsWith('event:'))
      const dataLine = lines.find((l) => l.startsWith('data:'))
      if (!eventLine || !dataLine) continue
      const event = eventLine.replace('event:', '').trim()
      const payload = JSON.parse(dataLine.replace('data:', '').trim())

      if (event === 'step') {
        if (!completedNodes.value.includes(payload.node)) {
          completedNodes.value.push(payload.node)
        }
        const audit = payload.audit
        appendLiveEvent(
          audit?.step || payload.node,
          audit?.status || 'ok',
          audit?.summary || `Completed step ${payload.node}`,
          audit?.actor || 'workflow',
          audit?.payload
        )
        const nextNode = NEXT_STAGE[payload.node]
        if (nextNode) {
          currentNode.value = nextNode
          statusMessage.value = STAGE_MESSAGES[nextNode] || `Running ${nextNode}...`
        } else {
          currentNode.value = payload.node
          statusMessage.value = STAGE_MESSAGES[payload.node] || `Running ${payload.node}...`
        }
      } else if (event === 'interrupt') {
        if (!completedNodes.value.includes('multimodal_ocr')) {
          completedNodes.value.push('multimodal_ocr')
        }
        currentNode.value = 'human_review'
        statusMessage.value = STAGE_MESSAGES.human_review
        const intr = payload.interrupt?.[0]
        if (intr) {
          lowConfFields.value = intr.low_confidence_fields || []
          reviewFields.value = { ...(intr.fields || {}) }
        }
        if (active.value) await selectInvoice(active.value.id)
        appendLiveEvent(
          'human_review',
          'paused',
          `Waiting for human confirmation (low confidence: ${(lowConfFields.value || []).join(', ') || 'n/a'})`,
          'human'
        )
      } else if (event === 'done') {
        if (currentNode.value && !completedNodes.value.includes(currentNode.value)) {
          completedNodes.value.push(currentNode.value)
        }
        active.value = payload
        reviewFields.value = { ...(payload.ocr_result?.fields || {}) }
        traceEvents.value = payload.audit_events || []
        currentNode.value = ''
        statusMessage.value = ''
        if (payload.status === 'blocked') {
          confirmedSubIndices.value = []
          selectedSubIndex.value = 0
        }
      } else if (event === 'error') {
        errorBanner.value = payload.message || 'Workflow execution error'
        statusMessage.value = ''
      }
    }
  }
}

function revalidateCurrentSubOrSubmit() {
  if (!isMultiInvoice.value) {
    revalidateBlocked()
    return
  }
  editedSubInvoices.value[selectedSubIndex.value] = { ...reviewFields.value }
  if (!confirmedSubIndices.value.includes(selectedSubIndex.value)) {
    confirmedSubIndices.value.push(selectedSubIndex.value)
  }
  const nextUnconfirmed = detectedInvoices.value.findIndex(
    (_, i) => !confirmedSubIndices.value.includes(i)
  )
  if (nextUnconfirmed !== -1) {
    selectSubInvoice(nextUnconfirmed)
    return
  }
  const firstFields = editedSubInvoices.value[0] || reviewFields.value
  reviewFields.value = { ...firstFields }
  reviewNote.value =
    reviewNote.value ||
    `Re-validated all ${detectedInvoices.value.length} invoices in document`
  revalidateBlocked()
}

async function revalidateBlocked() {
  if (!active.value) return
  running.value = true
  errorBanner.value = ''
  statusMessage.value = 'Re-validating edited invoice fields...'
  try {
    const res = await fetch(`/api/invoices/${active.value.id}/revalidate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        fields: reviewFields.value,
        reviewer_note: reviewNote.value || 'Edited and re-submitted after validation failure',
      }),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }))
      throw new Error(err.detail || 'Re-validation failed')
    }
    const updated: InvoiceDetail = await res.json()
    active.value = updated
    reviewFields.value = { ...(updated.ocr_result?.fields || {}) }
    reviewNote.value = ''
    await refreshList()
  } catch (e: any) {
    errorBanner.value = e?.message || String(e)
  } finally {
    running.value = false
    statusMessage.value = ''
  }
}

async function submitHumanReview() {
  if (!active.value) return
  running.value = true
  errorBanner.value = ''
  try {
    await consumeSse(`/api/invoices/${active.value.id}/review`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        fields: reviewFields.value,
        reviewer_note: reviewNote.value || 'Confirmed by finance reviewer',
      }),
    })
    reviewNote.value = ''
    await refreshList()
  } catch (e: any) {
    errorBanner.value = e?.message || String(e)
  } finally {
    running.value = false
  }
}

function handleFileInput(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  const fd = new FormData()
  fd.append('file', file)
  uploadAndRun(fd)
  input.value = ''
}

function handleDrop(ev: DragEvent) {
  isDragging.value = false
  const file = ev.dataTransfer?.files?.[0]
  if (!file) return
  const fd = new FormData()
  fd.append('file', file)
  uploadAndRun(fd)
}

function runSample(sampleId: string) {
  const fd = new FormData()
  fd.append('sample_id', sampleId)
  uploadAndRun(fd)
}

function confidenceOf(key: string): number | null {
  const val = active.value?.ocr_result?.confidences?.[key]
  return typeof val === 'number' ? val : null
}

function statusBadge(status: string) {
  const map: Record<string, string> = {
    submitted: 'bg-emerald-100 text-emerald-800 border-emerald-200',
    blocked: 'bg-rose-100 text-rose-800 border-rose-200',
    awaiting_review: 'bg-amber-100 text-amber-800 border-amber-200',
    processing: 'bg-sky-100 text-sky-800 border-sky-200',
    error: 'bg-red-100 text-red-800 border-red-200',
  }
  return map[status] || 'bg-slate-100 text-slate-700 border-slate-200'
}

onMounted(() => {
  void loadInitial()
  void fetchRuntime()
  void fetchWorkflowGraph()
  runtimeTimer = window.setInterval(fetchRuntime, 15000)
})

onUnmounted(() => {
  if (runtimeTimer) window.clearInterval(runtimeTimer)
})
</script>

<template>
  <div class="min-h-screen bg-slate-50 text-slate-900">
    <!-- Top Header -->
    <header class="border-b border-slate-200 bg-white">
      <div class="mx-auto flex max-w-7xl items-center justify-between px-6 py-4">
        <div>
          <h1 class="text-lg font-semibold tracking-tight text-slate-900">
            e-Invoice Compliance Workbench
          </h1>
          <p class="text-xs text-slate-500">
            LangGraph Fixed Workflow · Multimodal LLM OCR · Agent Runtime Validation &amp; MCP Gateway
          </p>
        </div>
        <div class="flex items-center gap-3 text-xs text-slate-500">
          <span class="rounded-full bg-slate-100 px-3 py-1 font-medium text-slate-700">
            MyInvois / InvoiceNow Demo
          </span>
        </div>
      </div>
    </header>

    <main class="mx-auto max-w-7xl space-y-6 px-6 py-6">
      <div
        v-if="errorBanner"
        class="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
      >
        {{ errorBanner }}
      </div>

      <!-- Upload & Sample Selector -->
      <section class="grid gap-4 lg:grid-cols-3">
        <div
          class="flex flex-col items-center justify-center rounded-xl border-2 border-dashed p-6 text-center transition"
          :class="isDragging ? 'border-indigo-500 bg-indigo-50' : 'border-slate-300 bg-white'"
          @dragover.prevent="isDragging = true"
          @dragleave.prevent="isDragging = false"
          @drop.prevent="handleDrop"
        >
          <p class="text-sm font-medium text-slate-800">Drop invoice PDF / PNG / JPG</p>
          <p class="mt-1 text-xs text-slate-500">Max 20 MB · Extracted via Multimodal LLM</p>
          <div class="mt-4 flex items-center gap-2">
            <label class="cursor-pointer rounded-lg bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800">
              Select File
              <input type="file" class="hidden" accept=".pdf,image/*" @change="handleFileInput" />
            </label>
            <button
              type="button"
              :disabled="running || !exampleSample"
              class="rounded-lg border border-indigo-300 bg-white px-4 py-2 text-xs font-medium text-indigo-700 hover:bg-indigo-50 disabled:cursor-not-allowed disabled:opacity-50"
              @click="exampleSample && runSample(exampleSample.id)"
            >
              Use Sample
            </button>
          </div>
        </div>

        <div class="grid gap-3 sm:grid-cols-3 lg:col-span-2">
          <button
            v-for="s in samples"
            :key="s.id"
            :disabled="running"
            class="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 text-left shadow-xs transition hover:border-indigo-400 hover:shadow-sm disabled:opacity-50"
            @click="runSample(s.id)"
          >
            <div>
              <p class="text-sm font-semibold text-slate-900">{{ s.title }}</p>
              <p class="mt-1 text-xs text-slate-600">{{ s.scenario }}</p>
            </div>
            <p class="mt-3 text-[11px] font-medium text-indigo-600">
              {{ s.expected_outcome }}
            </p>
          </button>
        </div>
      </section>

      <!-- Active Pipeline Stepper -->
      <section v-if="active" class="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div class="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-3">
            <h2 class="text-sm font-semibold text-slate-900">{{ active.filename }}</h2>
            <span
              class="rounded-full border px-2.5 py-0.5 text-xs font-medium uppercase"
              :class="statusBadge(active.status)"
            >
              {{ active.status.replace('_', ' ') }}
            </span>
          </div>
          <span class="text-xs text-slate-400">ID: {{ active.id }}</span>
        </div>

        <!-- Live Processing Status Banner -->
        <div
          v-if="running"
          class="mb-4 flex items-center gap-3 rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2.5 text-xs font-medium text-indigo-800"
        >
          <span class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent"></span>
          <span>{{ statusMessage || 'Processing invoice...' }}</span>
        </div>

        <div class="grid grid-cols-5 gap-2">
          <div
            v-for="st in STAGES"
            :key="st.key"
            class="flex items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-center text-xs font-medium transition"
            :class="
              currentNode === st.key && st.key === 'human_review'
                ? 'border-amber-400 bg-amber-50 text-amber-800'
                : currentNode === st.key
                  ? 'border-indigo-500 bg-indigo-50 text-indigo-700 animate-pulse'
                  : completedNodes.includes(st.key) || active.audit_events.some((e) => e.step === st.key)
                    ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                    : 'border-slate-200 bg-slate-50 text-slate-400'
            "
          >
            <span
              v-if="currentNode === st.key && running"
              class="h-2.5 w-2.5 animate-spin rounded-full border border-indigo-600 border-t-transparent"
            ></span>
            <span
              v-else-if="completedNodes.includes(st.key) || active.audit_events.some((e) => e.step === st.key)"
              class="font-bold"
            >
              ✓
            </span>
            <span>{{ st.label }}</span>
          </div>
        </div>
      </section>

      <!-- Split Pane: Preview + OCR / Review + Validation -->
      <section v-if="active" class="grid gap-6 lg:grid-cols-2">
        <!-- Left: Invoice Preview -->
        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <h3 class="mb-3 text-sm font-semibold text-slate-900">Invoice Document</h3>
          <div class="flex min-h-[420px] items-center justify-center overflow-hidden rounded-lg bg-slate-100">
            <iframe v-if="isPdf" :src="previewUrl" class="h-[520px] w-full" />
            <img
              v-else
              :src="previewUrl"
              :alt="active.filename"
              title="Click to view full size"
              class="max-h-[520px] w-auto cursor-zoom-in object-contain transition hover:opacity-95"
              @click="showImageModal = true"
            />
          </div>
        </div>

        <!-- Right: OCR Fields + HITL + Report + UIN -->
        <div class="space-y-4">
          <!-- Human Review Alert -->
          <div
            v-if="active.status === 'awaiting_review'"
            class="rounded-xl border border-amber-300 bg-amber-50 p-4"
          >
            <h3 class="text-sm font-semibold text-amber-900">
              Human Confirmation Required (Low OCR Confidence &lt; 0.85)
            </h3>
            <p class="mt-1 text-xs text-amber-800">
              Please verify the highlighted fields before continuing to compliance rule checks.
            </p>
          </div>

          <!-- Extracted OCR Fields -->
          <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
            <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div class="flex flex-wrap items-center gap-2">
                <h3 class="text-sm font-semibold text-slate-900">
                  Extracted Fields (Multimodal OCR)
                </h3>
                <span
                  v-if="reviewFields?.country || active.ocr_result?.fields?.country"
                  class="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-700"
                >
                  {{ COUNTRY_LABELS[activeCountry] }}
                </span>
                <span
                  v-if="detectedInvoices.length > 1"
                  class="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-semibold text-indigo-700"
                >
                  {{ detectedInvoices.length }} invoices detected
                </span>
              </div>
              <span v-if="active.ocr_result?.model" class="text-[11px] text-slate-500">
                {{ active.ocr_result.model }}
              </span>
            </div>

            <div v-if="detectedInvoices.length > 1" class="mb-3 flex flex-wrap gap-1.5">
              <button
                v-for="(sub, idx) in detectedInvoices"
                :key="idx"
                type="button"
                class="flex items-center gap-1 rounded-md border px-2.5 py-1 text-[11px] font-medium transition"
                :class="
                  selectedSubIndex === idx
                    ? 'border-indigo-500 bg-indigo-50 text-indigo-700'
                    : confirmedSubIndices.includes(idx)
                      ? 'border-emerald-300 bg-emerald-50 text-emerald-700'
                      : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                "
                @click="selectSubInvoice(idx)"
              >
                <span v-if="confirmedSubIndices.includes(idx)" class="font-bold">✓</span>
                <span>Invoice #{{ idx + 1 }}</span>
                <span v-if="sub.fields?.invoice_number" class="text-slate-400">
                  ({{ sub.fields.invoice_number }})
                </span>
              </button>
            </div>

            <div class="grid grid-cols-2 gap-3">
              <div v-for="field in visibleFields" :key="field.key" class="space-y-1">
                <div class="flex items-center justify-between gap-1">
                  <label class="flex items-center gap-1 text-[11px] font-medium uppercase text-slate-500">
                    <span>{{ field.label }}</span>
                    <span v-if="field.required" class="text-rose-500" title="Required">*</span>
                    <span
                      v-else
                      class="rounded bg-slate-100 px-1 py-0.5 text-[9px] font-normal normal-case text-slate-500"
                      :title="field.hint || 'Optional / conditional'"
                    >
                      Optional
                    </span>
                  </label>
                  <span
                    v-if="confidenceOf(field.key) !== null"
                    class="rounded px-1.5 py-0.5 text-[10px] font-semibold"
                    :class="
                      (confidenceOf(field.key) ?? 0) >= 0.85
                        ? 'bg-emerald-100 text-emerald-700'
                        : 'bg-amber-200 text-amber-900'
                    "
                  >
                    {{ ((confidenceOf(field.key) ?? 0) * 100).toFixed(0) }}%
                  </span>
                </div>
                <input
                  v-model="reviewFields[field.key]"
                  :readonly="active.status !== 'awaiting_review' && active.status !== 'blocked'"
                  class="w-full rounded-md border px-2.5 py-1.5 text-xs"
                  :class="
                    active.status === 'awaiting_review' && lowConfFields.includes(field.key)
                      ? 'border-amber-400 bg-amber-50'
                      : active.status === 'blocked' && failedFieldKeys.has(field.key)
                        ? 'border-rose-500 bg-rose-50/40 focus:border-rose-600 focus:outline-none'
                        : active.status === 'blocked'
                          ? 'border-slate-300 bg-white focus:border-indigo-500 focus:outline-none'
                          : 'border-slate-200 bg-slate-50'
                  "
                />
              </div>
            </div>

            <div v-if="active.status === 'blocked'" class="mt-4 flex gap-2">
              <input
                v-model="reviewNote"
                placeholder="Optional edit note before re-validation..."
                class="flex-1 rounded-md border border-slate-300 px-3 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
              />
              <button
                :disabled="running"
                class="rounded-md bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                @click="revalidateCurrentSubOrSubmit"
              >
                {{
                  !isMultiInvoice
                    ? 'Re-validate & Submit'
                    : allSubConfirmed || confirmedSubIndices.length === detectedInvoices.length - 1
                      ? `Re-validate All (${detectedInvoices.length}) & Submit`
                      : `Confirm Invoice #${selectedSubIndex + 1} & Next`
                }}
              </button>
            </div>

            <div v-if="active.status === 'awaiting_review'" class="mt-4 flex gap-2">
              <input
                v-model="reviewNote"
                placeholder="Optional reviewer note..."
                class="flex-1 rounded-md border border-slate-300 px-3 py-1.5 text-xs"
              />
              <button
                :disabled="running"
                class="rounded-md bg-amber-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
                @click="confirmCurrentSubOrSubmit"
              >
                {{
                  !isMultiInvoice
                    ? 'Confirm & Continue'
                    : allSubConfirmed || confirmedSubIndices.length === detectedInvoices.length - 1
                      ? `Confirm All (${detectedInvoices.length}) & Continue`
                      : `Confirm Invoice #${selectedSubIndex + 1} & Next`
                }}
              </button>
            </div>
          </div>

        </div>
      </section>

      <!-- Full-width Compliance Report & Tax Receipt -->
      <section v-if="active && (active.validation_result || active.tax_receipt)" class="space-y-4">
        <div
          v-if="active.validation_result"
          class="rounded-xl border p-5 shadow-xs"
          :class="
            active.validation_result.passed
              ? 'border-emerald-200 bg-emerald-50/40'
              : 'border-rose-200 bg-rose-50/50'
          "
        >
          <div class="mb-3 flex items-center justify-between">
            <h3 class="text-sm font-semibold">
              {{
                active.validation_result.passed
                  ? 'Compliance Passed'
                  : 'Intercepted — Not Sent to Tax Authority'
              }}
            </h3>
            <span class="text-[11px] text-slate-500">
              {{ active.validation_result.execution_env }}
            </span>
          </div>

          <div
            v-if="active.validation_result.discrepancy"
            class="mb-3 rounded-lg border border-rose-300 bg-white px-3 py-2 text-xs text-rose-800"
          >
            Expected total
            <strong>{{ active.validation_result.discrepancy.expected_total.toFixed(2) }}</strong>
            vs actual
            <strong>{{ active.validation_result.discrepancy.actual_total.toFixed(2) }}</strong>
            (difference:
            <strong>{{ active.validation_result.discrepancy.difference.toFixed(2) }}</strong>)
          </div>

          <ul class="grid gap-2 md:grid-cols-2">
            <li
              v-for="r in active.validation_result.rules"
              :key="r.code"
              class="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs"
            >
              <div class="flex items-center justify-between">
                <span class="font-semibold">{{ r.code }} · {{ r.name }}</span>
                <span
                  class="font-semibold"
                  :class="r.passed ? 'text-emerald-600' : 'text-rose-600'"
                >
                  {{ r.passed ? 'PASS' : 'FAIL' }}
                </span>
              </div>
              <p class="mt-0.5 text-slate-600">{{ r.message }}</p>
              <p v-if="r.suggestion" class="mt-1 font-medium text-indigo-700">
                Fix: {{ r.suggestion }}
              </p>
            </li>
          </ul>
        </div>

        <div
          v-if="active.tax_receipt"
          class="rounded-xl border border-emerald-300 bg-emerald-50 p-5"
        >
          <h3 class="text-sm font-semibold text-emerald-900">Tax Authority UIN Receipt</h3>
          <dl class="mt-2 grid grid-cols-2 gap-2 text-xs md:grid-cols-4">
            <div>
              <dt class="text-emerald-700">UIN</dt>
              <dd class="font-mono font-semibold text-emerald-950">{{ active.tax_receipt.uin }}</dd>
            </div>
            <div>
              <dt class="text-emerald-700">Channel</dt>
              <dd class="font-medium text-emerald-950">{{ active.tax_receipt.channel }}</dd>
            </div>
            <div class="col-span-2">
              <dt class="text-emerald-700">Receipt Hash</dt>
              <dd class="truncate font-mono text-[11px] text-emerald-900">
                {{ active.tax_receipt.receipt_hash }}
              </dd>
            </div>
          </dl>
        </div>
      </section>

      <!-- Audit History Table -->
      <section class="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <h2 class="mb-3 text-sm font-semibold text-slate-900">Processed Invoices &amp; Audit Trail</h2>
        <div class="overflow-x-auto">
          <table class="w-full text-left text-xs">
            <thead class="border-b border-slate-200 text-slate-500">
              <tr>
                <th class="pb-2 font-medium">File</th>
                <th class="pb-2 font-medium">Invoice No.</th>
                <th class="pb-2 font-medium">Total</th>
                <th class="pb-2 font-medium">Status</th>
                <th class="pb-2 font-medium">UIN</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              <tr
                v-for="inv in invoices"
                :key="inv.id"
                class="cursor-pointer hover:bg-slate-50"
                @click="selectInvoice(inv.id)"
              >
                <td class="py-2 font-medium text-slate-800">{{ inv.filename }}</td>
                <td class="py-2 text-slate-600">{{ inv.invoice_number || '-' }}</td>
                <td class="py-2 text-slate-600">
                  {{ inv.total_amount != null ? `${inv.currency} ${inv.total_amount.toFixed(2)}` : '-' }}
                </td>
                <td class="py-2">
                  <span
                    class="rounded-full border px-2 py-0.5 text-[10px] font-medium uppercase"
                    :class="statusBadge(inv.status)"
                  >
                    {{ inv.status.replace('_', ' ') }}
                  </span>
                </td>
                <td class="py-2 font-mono text-[11px] text-emerald-700">{{ inv.uin || '-' }}</td>
              </tr>
              <tr v-if="invoices.length === 0">
                <td colspan="5" class="py-6 text-center text-slate-400">
                  No invoices processed yet. Upload a file or click a demo sample above.
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- Agent Architecture & Real-time Request Trace -->
      <ArchitectureTraceCard
        :active="active"
        :current-node="currentNode"
        :completed-nodes="completedNodes"
        :running="running"
        :runtime="runtime"
        :events="traceEvents"
        :graph="workflowGraph"
        :thread-id="active?.thread_id"
      />
    </main>

    <!-- Full-size Image Lightbox -->
    <div
      v-if="showImageModal && active && !isPdf"
      class="fixed inset-0 z-50 flex flex-col bg-slate-950/90 p-4"
      @click.self="showImageModal = false"
    >
      <div class="mb-3 flex items-center justify-between text-xs text-slate-200">
        <span class="font-medium">{{ active.filename }}</span>
        <div class="flex items-center gap-3">
          <a
            :href="previewUrl"
            target="_blank"
            rel="noopener"
            class="rounded-md bg-white/10 px-3 py-1.5 hover:bg-white/20"
          >
            Open in New Tab
          </a>
          <button
            type="button"
            class="rounded-md bg-white/10 px-3 py-1.5 hover:bg-white/20"
            @click="showImageModal = false"
          >
            Close
          </button>
        </div>
      </div>
      <div class="flex-1 overflow-auto text-center" @click.self="showImageModal = false">
        <img
          :src="previewUrl"
          :alt="active.filename"
          class="mx-auto max-w-none cursor-zoom-out"
          @click="showImageModal = false"
        />
      </div>
    </div>
  </div>
</template>
