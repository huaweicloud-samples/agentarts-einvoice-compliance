export interface AuditEvent {
  id: number
  step: string
  actor: string
  status: string
  summary: string
  payload?: Record<string, any> | null
  created_at: string
}

export interface ValidationRule {
  code: string
  name: string
  passed: boolean
  severity: string
  message: string
  suggestion: string
}

export interface ValidationResult {
  passed: boolean
  rules: ValidationRule[]
  failed_codes: string[]
  discrepancy?: {
    subtotal: number
    tax_amount: number
    expected_total: number
    actual_total: number
    difference: number
  } | null
  summary: string
  execution_env?: string
}

export interface InvoiceDetail {
  id: string
  thread_id: string
  filename: string
  content_type: string
  obs_key: string
  report_obs_key: string
  status: string
  invoice_number?: string | null
  supplier_name?: string | null
  total_amount?: number | null
  currency: string
  ocr_result?: {
    fields: Record<string, any>
    confidences: Record<string, number>
    invoices?: Array<{
      fields: Record<string, any>
      confidences: Record<string, number>
    }>
    invoice_count?: number
    notes?: string
    model?: string
  } | null
  validation_result?: ValidationResult | null
  tax_receipt?: {
    uin: string
    status: string
    submitted_at: string
    receipt_hash: string
    channel?: string
  } | null
  uin?: string | null
  error_message?: string | null
  created_at: string
  updated_at: string
  audit_events: AuditEvent[]
}

export interface RuntimeInfo {
  status: string
  project?: string
  version?: string
  vision_model?: string
  vision_base_url?: string
  region?: string
  tax_gateway_mode?: string
  gateway_active?: boolean
  obs_enabled?: boolean
  obs_bucket?: string
  db_mode?: 'local' | 'online' | string
}

export interface WorkflowGraphEdge {
  source: string
  target: string
  conditional: boolean
  condition?: string | null
}

export interface WorkflowGraphNode {
  id: string
  label: string
  kind: 'start' | 'end' | 'node'
}

export interface WorkflowGraph {
  engine: string
  entry: string
  finish: string
  checkpointer: string
  interrupt_node: string
  nodes: WorkflowGraphNode[]
  edges: WorkflowGraphEdge[]
}

export interface SampleInvoice {
  id: string
  title: string
  scenario: string
  expected_outcome: string
  filename: string
}
