// JSON responses from /api/v1/analytics.
export interface PercentileResult {
  resource_uid: string
  period_type: string
  period_start_utc: string
  metric_code: string
  percentile: number
  value: number | null
  method: string
  observation_count: number
  source_granularity: string
  computed_at: string
}

export interface TrendResult {
  resource_uid: string
  metric_code: string
  window_start: string
  window_end: string
  slope: number
  r_squared: number
  r_squared_available: boolean
  computed_at: string
}

export interface WorkloadPattern {
  resource_uid: string
  window_start: string
  window_end: string
  peak_hours: number[] | null
  peak_frequency: number
  avg_peak_duration: number
  intensity_band: string
  available_metrics: string[] | null
  computed_at: string
}

export interface CapacityAnalysis {
  resource_uid: string
  period_type: string
  period_start_utc: string
  current_vcores: number
  headroom_pct: number
  peak_utilization: number
  growth_rate_vcores: number
  recommended_vcores: number
  capacity_e: number
  computed_at: string
}

export interface CostAnalysis {
  resource_uid: string
  period_start_utc: string
  period_end_utc: string
  currency: string
  actual_monthly_cost: number
  cost_per_vcore: number
  projected_monthly: number
  savings_vs_current: number
  cost_e: number
  available: boolean
  computed_at: string
}

export interface DESComponents {
  resource_uid: string
  period_type: string
  period_start_utc: string
  capacity_e: number
  cost_e: number
  performance_e: number
  weights_version: string
  computed_at: string
}

export interface FeatureSnapshotRow {
  resource_uid: string
  period_type: string
  period_start_utc: string
  period_end_utc: string
  compute_model: string
  capacity_vcores: number
  cpu_avg: number
  cpu_p50: number | null
  cpu_p95: number | null
  cpu_p99: number | null
  cpu_max: number
  cpu_slope: number
  data_io_avg: number
  data_io_p95: number | null
  log_write_avg: number
  log_write_p95: number | null
  sessions_avg: number
  sessions_p95: number | null
  workers_avg: number
  storage_used_pct: number
  storage_used_bytes: number
  storage_growth_bytes: number
  is_peak_hour: boolean
  day_of_week: number
  hour_of_day: number
  workload_intensity: number
  deadlock_count: number
  latency_p95_ms: number | null
  available_metrics: string[] | null
  computed_at: string
}

export interface ForecastResponse {
  forecast_uid: string
  model_version_id: number | null
  resource_uid: string
  target_metric: string
  horizon_steps: number
  step_unit: string
  period_start_utc: string
  y_pred: number
  y_lower: number | null
  y_upper: number | null
  alpha: number
  generated_at: string
}
