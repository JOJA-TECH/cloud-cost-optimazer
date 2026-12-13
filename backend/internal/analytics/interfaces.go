package analytics

import (
	"context"
	"time"

	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/ai"
	"github.com/google/uuid"
)

// AnalyticsEngine is the core analytical contract (Module 5). It produces
// evidence: percentiles, trends, patterns, capacity/cost analysis, feature
// snapshots, training datasets, and forecast requests. It never makes final
// business recommendations (that is Module 7).
type AnalyticsEngine interface {
	// ComputeFeatureSnapshot computes an hourly (period_type='1h') feature
	// snapshot for a resource in [from, to), writing to feat.feature_snapshot
	// and feat.percentile_statistic. Idempotent by
	// (resource_id, period_type, period_start_utc).
	ComputeFeatureSnapshot(ctx context.Context, resourceUID uuid.UUID, from, to time.Time) (int, error)

	// ComputePercentiles calculates exact percentiles from raw.metric_sample
	// for a metric/window and writes feat.percentile_statistic.
	// If raw.metric_sample has no observations → method='not_available', value=NULL, obs=0.
	ComputePercentiles(ctx context.Context, resourceUID uuid.UUID, metricCode string, from, to time.Time, periodType string) ([]PercentileResult, error)

	// ComputeTrends calculates slopes (slope) and R² over hourly series and
	// updates feat.feature_snapshot (cpu_slope, storage_growth_bytes).
	ComputeTrends(ctx context.Context, resourceUID uuid.UUID, from, to time.Time) ([]TrendResult, error)

	// DetectWorkloadPatterns identifies peak hours, frequency/duration of
	// peaks, intensity bands. Writes to feat.feature_snapshot
	// (is_peak_hour, workload_intensity, workload_run_id).
	DetectWorkloadPatterns(ctx context.Context, resourceUID uuid.UUID, from, to time.Time) (WorkloadPattern, error)

	// AnalyzeCapacity computes headroom, peak%, growth rate, recommended vcores.
	// Writes capacity_e component to opt.efficiency_score.
	AnalyzeCapacity(ctx context.Context, resourceUID uuid.UUID, periodType string, periodStart time.Time) (CapacityAnalysis, error)

	// AnalyzeCosts computes cost per vCore, projected monthly, vs candidates.
	// Writes cost_e component to opt.efficiency_score.
	AnalyzeCosts(ctx context.Context, resourceUID uuid.UUID, from, to time.Time) (CostAnalysis, error)

	// BuildTrainingDataset creates/updates ml.training_dataset with
	// feature_codes, target_column, split_strategy, dataset_hash. Returns dataset_id.
	BuildTrainingDataset(ctx context.Context, spec TrainingDatasetSpec) (int64, error)

	// RequestForecast triggers the ML service (Module 6) via MLPort for a
	// resource/horizon. ML service writes ml.forecast; this returns forecast_uid.
	RequestForecast(ctx context.Context, req ForecastRequest) (uuid.UUID, error)

	// ComputeDESComponents calculates capacity_e, cost_e, performance_e for a
	// resource/period and writes/updates opt.efficiency_score (without weights;
	// Module 7 applies weights). weights_version='v1_equal' in Release 1.0.
	ComputeDESComponents(ctx context.Context, resourceUID uuid.UUID, periodType string, periodStart time.Time) (DESComponents, error)
}

// AnalyticsResultRepository provides read access to analytical evidence for
// consumers (Module 7, dashboards, ML).
type AnalyticsResultRepository interface {
	// FeatureSnapshot returns snapshots from feat.feature_snapshot.
	FeatureSnapshot(ctx context.Context, resourceUID uuid.UUID, periodType string, from, to time.Time, limit int) ([]FeatureSnapshotRow, error)

	// PercentileStatistic returns exact percentiles from feat.percentile_statistic.
	PercentileStatistic(ctx context.Context, resourceUID uuid.UUID, metricCode string, periodType string, from, to time.Time) ([]PercentileResult, error)

	// Trend returns computed trends (cpu_slope, storage_growth_bytes).
	Trend(ctx context.Context, resourceUID uuid.UUID, from, to time.Time) ([]TrendResult, error)

	// WorkloadPattern returns detected pattern for a resource/window.
	WorkloadPattern(ctx context.Context, resourceUID uuid.UUID, from, to time.Time) (WorkloadPattern, error)

	// CapacityAnalysis / CostAnalysis / DESComponents for Module 7.
	CapacityAnalysis(ctx context.Context, resourceUID uuid.UUID, periodType string, periodStart time.Time) (CapacityAnalysis, error)
	CostAnalysis(ctx context.Context, resourceUID uuid.UUID, from, to time.Time) (CostAnalysis, error)
	DESComponents(ctx context.Context, resourceUID uuid.UUID, periodType string, periodStart time.Time) (DESComponents, error)

	// TrainingDataset returns dataset spec for ML module.
	TrainingDataset(ctx context.Context, name string, version int) (TrainingDatasetSpec, error)

	// Forecasts returns forecast rows from contract.v_forecast, optionally
	// filtered by resource_uid, target_metric and [from, to).
	Forecasts(ctx context.Context, resourceUID uuid.UUID, targetMetric string, from, to time.Time) ([]ForecastResponse, error)
}

// MLPort is the contract to the external Python ML service (Module 6).
// Defined in backend/internal/ai; aliased here so existing references to
// analytics.MLPort keep compiling.
type MLPort = ai.MLPort

// ---- DTOs ----

// PercentileResult is one row of feat.percentile_statistic.
type PercentileResult struct {
	ResourceUID       uuid.UUID `json:"resource_uid"`
	PeriodType        string    `json:"period_type"`
	PeriodStartUTC    time.Time `json:"period_start_utc"`
	MetricCode        string    `json:"metric_code"`
	Percentile        float64   `json:"percentile"`
	Value             *float64  `json:"value"`
	Method            string    `json:"method"` // 'exact_sample' | 'weighted_histogram' | 'not_available'
	ObservationCount  int       `json:"observation_count"`
	SourceGranularity string    `json:"source_granularity"`
	ComputedAt        time.Time `json:"computed_at"`
}

// TrendResult represents a computed slope/R² over a window.
type TrendResult struct {
	ResourceUID       uuid.UUID `json:"resource_uid"`
	MetricCode        string    `json:"metric_code"`
	WindowStart       time.Time `json:"window_start"`
	WindowEnd         time.Time `json:"window_end"`
	Slope             float64   `json:"slope"` // per hour
	RSquared          float64   `json:"r_squared"`
	RSquaredAvailable bool      `json:"r_squared_available"` // false when R² is not backed by a computed result
	ComputedAt        time.Time `json:"computed_at"`
}

// WorkloadPattern captures peak hours, frequency/duration of peaks, intensity.
type WorkloadPattern struct {
	ResourceUID      uuid.UUID `json:"resource_uid"`
	WindowStart      time.Time `json:"window_start"`
	WindowEnd        time.Time `json:"window_end"`
	PeakHours        []int     `json:"peak_hours"`        // 0-23
	PeakFrequency    float64   `json:"peak_frequency"`    // peaks per day
	AvgPeakDuration  float64   `json:"avg_peak_duration"` // hours
	IntensityBand    string    `json:"intensity_band"`    // 'low' | 'medium' | 'high'
	WorkloadRunID    *int64    `json:"-"`                 // if window falls in a controlled run
	AvailableMetrics []string  `json:"available_metrics"` // distinguishes a measured zero from an unavailable metric
	ComputedAt       time.Time `json:"computed_at"`
}

// CapacityAnalysis is the capacity evidence for Module 7.
type CapacityAnalysis struct {
	ResourceUID       uuid.UUID `json:"resource_uid"`
	PeriodType        string    `json:"period_type"`
	PeriodStartUTC    time.Time `json:"period_start_utc"`
	CurrentVCores     float64   `json:"current_vcores"`
	HeadroomPct       float64   `json:"headroom_pct"`
	PeakUtilization   float64   `json:"peak_utilization"`
	GrowthRateVCores  float64   `json:"growth_rate_vcores"` // per day
	RecommendedVCores float64   `json:"recommended_vcores"`
	CapacityE         float64   `json:"capacity_e"` // 0-1 component for DES
	ComputedAt        time.Time `json:"computed_at"`
}

// CostAnalysis is the cost evidence for Module 7.
type CostAnalysis struct {
	ResourceUID       uuid.UUID `json:"resource_uid"`
	PeriodStartUTC    time.Time `json:"period_start_utc"`
	PeriodEndUTC      time.Time `json:"period_end_utc"`
	Currency          string    `json:"currency"`
	ActualMonthlyCost float64   `json:"actual_monthly_cost"`
	CostPerVCore      float64   `json:"cost_per_vcore"`
	ProjectedMonthly  float64   `json:"projected_monthly"`
	SavingsVsCurrent  float64   `json:"savings_vs_current"`
	CostE             float64   `json:"cost_e"`    // 0-1 component for DES
	Available         bool      `json:"available"` // false when cost fields contain placeholders
	ComputedAt        time.Time `json:"computed_at"`
}

// DESComponents are the three sub-scores for Database Efficiency Score.
// Module 7 applies weights (v1_equal = 1/3 each).
type DESComponents struct {
	ResourceUID    uuid.UUID `json:"resource_uid"`
	PeriodType     string    `json:"period_type"`
	PeriodStartUTC time.Time `json:"period_start_utc"`
	CapacityE      float64   `json:"capacity_e"`
	CostE          float64   `json:"cost_e"`
	PerformanceE   float64   `json:"performance_e"`
	WeightsVersion string    `json:"weights_version"` // 'v1_equal' in Release 1.0
	ComputedAt     time.Time `json:"computed_at"`
}

// FeatureSnapshotRow is a row from feat.feature_snapshot (wide table).
type FeatureSnapshotRow struct {
	ResourceUID        uuid.UUID `json:"resource_uid"`
	PeriodType         string    `json:"period_type"`
	PeriodStartUTC     time.Time `json:"period_start_utc"`
	PeriodEndUTC       time.Time `json:"period_end_utc"`
	SKUID              *int64    `json:"-"`
	ConfigSnapshotID   *int64    `json:"-"`
	ComputeModel       string    `json:"compute_model"`
	CapacityVCores     float64   `json:"capacity_vcores"`
	CPUAvg             float64   `json:"cpu_avg"`
	CPUP50             *float64  `json:"cpu_p50"`
	CPUP95             *float64  `json:"cpu_p95"`
	CPUP99             *float64  `json:"cpu_p99"`
	CPUMax             float64   `json:"cpu_max"`
	CPUSlope           float64   `json:"cpu_slope"`
	DataIOAvg          float64   `json:"data_io_avg"`
	DataIOP95          *float64  `json:"data_io_p95"`
	LogWriteAvg        float64   `json:"log_write_avg"`
	LogWriteP95        *float64  `json:"log_write_p95"`
	SessionsAvg        float64   `json:"sessions_avg"`
	SessionsP95        *float64  `json:"sessions_p95"`
	WorkersAvg         float64   `json:"workers_avg"`
	StorageUsedPct     float64   `json:"storage_used_pct"`
	StorageUsedBytes   int64     `json:"storage_used_bytes"`
	StorageGrowthBytes float64   `json:"storage_growth_bytes"`
	IsPeakHour         bool      `json:"is_peak_hour"`
	DayOfWeek          int       `json:"day_of_week"`
	HourOfDay          int       `json:"hour_of_day"`
	WorkloadIntensity  float64   `json:"workload_intensity"`
	WorkloadRunID      *int64    `json:"-"`
	DeadlockCount      int       `json:"deadlock_count"`
	LatencyP95Ms       *float64  `json:"latency_p95_ms"`
	AvailableMetrics   []string  `json:"available_metrics"` // distinguishes measured zeros from missing values
	ComputedAt         time.Time `json:"computed_at"`
}

func (r FeatureSnapshotRow) HasMetric(code string) bool {
	for _, available := range r.AvailableMetrics {
		if available == code {
			return true
		}
	}
	return false
}

func (p WorkloadPattern) HasMetric(code string) bool {
	for _, available := range p.AvailableMetrics {
		if available == code {
			return true
		}
	}
	return false
}

// TrainingDatasetSpec defines a versioned dataset for ML (ml.training_dataset).
type TrainingDatasetSpec struct {
	DatasetID      int64          `json:"dataset_id"`
	Name           string         `json:"name"`
	Version        int            `json:"version"`
	ResourceScope  string         `json:"resource_scope"` // 'all' or resource_uid
	PeriodStartUTC time.Time      `json:"period_start_utc"`
	PeriodEndUTC   time.Time      `json:"period_end_utc"`
	PeriodType     string         `json:"period_type"`
	FeatureCodes   []string       `json:"feature_codes"`
	TargetColumn   string         `json:"target_column"`
	SplitStrategy  map[string]any `json:"split_strategy"` // jsonb
	DatasetHash    string         `json:"dataset_hash"`
	CreatedBy      string         `json:"created_by"`
	CreatedAt      time.Time      `json:"created_at"`
}

// ForecastRequest is defined in backend/internal/ai; aliased here so existing
// references to analytics.ForecastRequest keep compiling.
type ForecastRequest = ai.ForecastRequest

// ForecastResponse is defined in backend/internal/ai; aliased here so existing
// references to analytics.ForecastResponse keep compiling.
type ForecastResponse = ai.ForecastResponse
