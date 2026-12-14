export interface Envelope<T> { data: T }
export interface Overview {
  mode: string
  idp_api_connected: boolean
  customer_data_connected: boolean
  bills: number
  annotations: number
  evaluations: number
  worker_jobs: Record<string, number>
}
export interface Health {
  status: string
  service: string
  database: string
  phase: string
}
export interface DemoJob {
  task_id: string
  status: 'PENDING' | 'RUNNING' | 'COMPLETED' | 'FAILED'
  job_type?: string
  result?: string | null
}
