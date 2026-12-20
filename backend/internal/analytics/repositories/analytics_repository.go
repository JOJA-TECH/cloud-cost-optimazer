package repositories

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/analytics"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/platform/database"
	"github.com/google/uuid"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

var (
	_ analytics.AnalyticsResultRepository = (*AnalyticsRepository)(nil)
)

type AnalyticsRepository struct {
	db *gorm.DB
}

func NewAnalyticsRepository(db *gorm.DB) *AnalyticsRepository {
	return &AnalyticsRepository{db: db}
}

// MigrateAnalyticsTables creates tables for SQLite tests.
func MigrateAnalyticsTables(db *gorm.DB) error {
	models := []any{
		&percentileStatRow{},
		&featureSnapshotRow{},
		&trainingDatasetRow{},
		&efficiencyScoreRow{},
	}
	for _, m := range models {
		if err := db.AutoMigrate(m); err != nil {
			return err
		}
	}
	return nil
}

// ---- row structs ----

type percentileStatRow struct {
	ResourceID        int64     `gorm:"column:resource_id;not null;primaryKey"`
	PeriodType        string    `gorm:"column:period_type;not null;primaryKey"`
	PeriodStartUTC    time.Time `gorm:"column:period_start_utc;not null;primaryKey"`
	MetricCode        string    `gorm:"column:metric_code;not null;primaryKey"`
	Percentile        float64   `gorm:"column:percentile;not null;primaryKey"`
	Value             *float64  `gorm:"column:value"`
	Method            string    `gorm:"column:method;not null"`
	ObservationCount  int       `gorm:"column:observation_count;not null"`
	SourceGranularity string    `gorm:"column:source_granularity;not null"`
	ComputedAt        time.Time `gorm:"column:computed_at;not null"`
}

func (percentileStatRow) TableName() string { return "percentile_statistic" }

type featureSnapshotRow struct {
	ResourceID         int64     `gorm:"column:resource_id;not null;primaryKey"`
	PeriodType         string    `gorm:"column:period_type;not null;primaryKey"`
	PeriodStartUTC     time.Time `gorm:"column:period_start_utc;not null;primaryKey"`
	PeriodEndUTC       time.Time `gorm:"column:period_end_utc;not null"`
	SKUID              *int64    `gorm:"column:sku_id"`
	ConfigSnapshotID   *int64    `gorm:"column:config_snapshot_id"`
	ComputeModel       string    `gorm:"column:compute_model"`
	CapacityVCores     float64   `gorm:"column:capacity_vcores"`
	CPUAvg             *float64  `gorm:"column:cpu_avg"`
	CPUP50             *float64  `gorm:"column:cpu_p50"`
	CPUP95             *float64  `gorm:"column:cpu_p95"`
	CPUP99             *float64  `gorm:"column:cpu_p99"`
	CPUMax             *float64  `gorm:"column:cpu_max"`
	CPUSlope           *float64  `gorm:"column:cpu_slope"`
	DataIOAvg          *float64  `gorm:"column:data_io_avg"`
	DataIOP95          *float64  `gorm:"column:data_io_p95"`
	LogWriteAvg        *float64  `gorm:"column:log_write_avg"`
	LogWriteP95        *float64  `gorm:"column:log_write_p95"`
	SessionsAvg        *float64  `gorm:"column:sessions_avg"`
	SessionsP95        *float64  `gorm:"column:sessions_p95"`
	WorkersAvg         *float64  `gorm:"column:workers_avg"`
	StorageUsedPct     *float64  `gorm:"column:storage_used_pct"`
	StorageUsedBytes   *int64    `gorm:"column:storage_used_bytes"`
	StorageGrowthBytes *float64  `gorm:"column:storage_growth_bytes"`
	IsPeakHour         bool      `gorm:"column:is_peak_hour"`
	DayOfWeek          int       `gorm:"column:day_of_week"`
	HourOfDay          int       `gorm:"column:hour_of_day"`
	WorkloadIntensity  *float64  `gorm:"column:workload_intensity"`
	WorkloadRunID      *int64    `gorm:"column:workload_run_id"`
	DeadlockCount      *int      `gorm:"column:deadlock_count"`
	LatencyP95Ms       *float64  `gorm:"column:latency_p95_ms"`
	ComputedAt         time.Time `gorm:"column:computed_at;not null"`
}

func (featureSnapshotRow) TableName() string { return "feature_snapshot" }

func featureMetricFloat(row analytics.FeatureSnapshotRow, code string, value float64) *float64 {
	if !row.HasMetric(code) {
		return nil
	}
	return &value
}

func featureMetricInt64(row analytics.FeatureSnapshotRow, code string, value int64) *int64 {
	if !row.HasMetric(code) {
		return nil
	}
	return &value
}

func featureMetricInt(row analytics.FeatureSnapshotRow, code string, value int) *int {
	if !row.HasMetric(code) {
		return nil
	}
	return &value
}

func valueOrZero[T any](value *T) T {
	if value == nil {
		var zero T
		return zero
	}
	return *value
}

func featureSnapshotAvailableMetrics(row featureSnapshotRow) []string {
	available := make([]string, 0, 19)
	fields := []struct {
		code      string
		available bool
	}{
		{"cpu_avg", row.CPUAvg != nil},
		{"cpu_p50", row.CPUP50 != nil},
		{"cpu_p95", row.CPUP95 != nil},
		{"cpu_p99", row.CPUP99 != nil},
		{"cpu_max", row.CPUMax != nil},
		{"cpu_slope", row.CPUSlope != nil},
		{"data_io_avg", row.DataIOAvg != nil},
		{"data_io_p95", row.DataIOP95 != nil},
		{"log_write_avg", row.LogWriteAvg != nil},
		{"log_write_p95", row.LogWriteP95 != nil},
		{"sessions_avg", row.SessionsAvg != nil},
		{"sessions_p95", row.SessionsP95 != nil},
		{"workers_avg", row.WorkersAvg != nil},
		{"storage_used_pct", row.StorageUsedPct != nil},
		{"storage_used_bytes", row.StorageUsedBytes != nil},
		{"storage_growth_bytes", row.StorageGrowthBytes != nil},
		{"workload_intensity", row.WorkloadIntensity != nil},
		{"deadlock_count", row.DeadlockCount != nil},
		{"latency_p95_ms", row.LatencyP95Ms != nil},
	}
	for _, field := range fields {
		if field.available {
			available = append(available, field.code)
		}
	}
	return available
}

type trainingDatasetRow struct {
	DatasetID      int64     `gorm:"column:dataset_id;primaryKey;autoIncrement"`
	Name           string    `gorm:"column:name;not null"`
	Version        int       `gorm:"column:version;not null"`
	ResourceScope  string    `gorm:"column:resource_scope;not null"`
	PeriodStartUTC time.Time `gorm:"column:period_start_utc;not null"`
	PeriodEndUTC   time.Time `gorm:"column:period_end_utc;not null"`
	PeriodType     string    `gorm:"column:period_type;not null"`
	FeatureCodes   string    `gorm:"column:feature_codes;type:jsonb;not null"`
	TargetColumn   string    `gorm:"column:target_column;not null"`
	SplitStrategy  string    `gorm:"column:split_strategy;type:jsonb;not null"`
	DatasetHash    string    `gorm:"column:dataset_hash"`
	CreatedBy      string    `gorm:"column:created_by"`
	CreatedAt      time.Time `gorm:"column:created_at;not null"`
}

func (trainingDatasetRow) TableName() string { return "training_dataset" }

type efficiencyScoreRow struct {
	ScoreID           int64     `gorm:"column:score_id;primaryKey;autoIncrement"`
	ResourceID        int64     `gorm:"column:resource_id;not null;uniqueIndex:ux_score_period"`
	PeriodType        string    `gorm:"column:period_type;not null;uniqueIndex:ux_score_period"`
	PeriodStartUTC    time.Time `gorm:"column:period_start_utc;not null;uniqueIndex:ux_score_period"`
	CapacityE         float64   `gorm:"column:capacity_e;not null"`
	CostE             float64   `gorm:"column:cost_e;not null"`
	PerformanceE      float64   `gorm:"column:performance_e;not null"`
	WeightCapacity    float64   `gorm:"column:weight_capacity;not null"`
	WeightCost        float64   `gorm:"column:weight_cost;not null"`
	WeightPerformance float64   `gorm:"column:weight_performance;not null"`
	WeightsVersion    string    `gorm:"column:weights_version;not null;uniqueIndex:ux_score_period"`
	DESScore          float64   `gorm:"column:des_score;not null"`
	ComputedAt        time.Time `gorm:"column:computed_at;not null"`
}

func (efficiencyScoreRow) TableName() string { return "efficiency_score" }

type forecastRow struct {
	ForecastUID    uuid.UUID `gorm:"column:forecast_uid;type:uuid;not null"`
	ModelVersionID *int64    `gorm:"column:model_version_id"`
	ResourceID     int64     `gorm:"column:resource_id;not null"`
	TargetMetric   string    `gorm:"column:target_metric;not null"`
	HorizonSteps   int       `gorm:"column:horizon_steps;not null"`
	StepUnit       string    `gorm:"column:step_unit;not null"`
	PeriodStartUTC time.Time `gorm:"column:period_start_utc;not null"`
	YPred          float64   `gorm:"column:y_pred;not null"`
	YLower         *float64  `gorm:"column:y_lower"`
	YUpper         *float64  `gorm:"column:y_upper"`
	Alpha          float64   `gorm:"column:alpha;not null"`
	GeneratedAt    time.Time `gorm:"column:generated_at;not null"`
}

func (forecastRow) TableName() string { return "v_forecast" }

// ---- helpers ----

func (r *AnalyticsRepository) ResolveResourceID(ctx context.Context, uid uuid.UUID) (int64, error) {
	var row struct {
		ResourceID int64 `gorm:"column:resource_id"`
	}
	err := r.db.WithContext(ctx).
		Table(database.TableName(r.db, "core", "resource")).
		Where("resource_uid = ?", uid).
		First(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return 0, analytics.NewError(analytics.CodeNotFound, "resource not found in cco_data", analytics.ErrNotFound)
	}
	return row.ResourceID, err
}

// ---- PercentileStatistic ----

func (r *AnalyticsRepository) WritePercentileStatistics(ctx context.Context, resourceID int64, stats []analytics.PercentileResult) (int, error) {
	if len(stats) == 0 {
		return 0, nil
	}
	now := time.Now().UTC()
	rows := make([]percentileStatRow, 0, len(stats))
	for _, s := range stats {
		rows = append(rows, percentileStatRow{
			ResourceID:        resourceID,
			PeriodType:        s.PeriodType,
			PeriodStartUTC:    s.PeriodStartUTC,
			MetricCode:        s.MetricCode,
			Percentile:        s.Percentile,
			Value:             s.Value,
			Method:            s.Method,
			ObservationCount:  s.ObservationCount,
			SourceGranularity: s.SourceGranularity,
			ComputedAt:        now,
		})
	}
	result := r.db.WithContext(ctx).
		Clauses(clause.OnConflict{
			Columns: []clause.Column{
				{Name: "resource_id"}, {Name: "period_type"}, {Name: "period_start_utc"},
				{Name: "metric_code"}, {Name: "percentile"},
			},
			DoUpdates: clause.AssignmentColumns([]string{
				"value", "method", "observation_count", "source_granularity", "computed_at",
			}),
		}).
		Table(database.TableName(r.db, "feat", "percentile_statistic")).
		Create(&rows)
	if result.Error != nil {
		return 0, result.Error
	}
	return int(result.RowsAffected), nil
}

func periodWindow(from, to time.Time) func(*gorm.DB) *gorm.DB {
	return func(db *gorm.DB) *gorm.DB {
		if !from.IsZero() {
			db = db.Where("period_start_utc >= ?", from.UTC())
		}
		if !to.IsZero() {
			db = db.Where("period_start_utc < ?", to.UTC())
		}
		return db
	}
}

func (r *AnalyticsRepository) PercentileStatistic(ctx context.Context, resourceUID uuid.UUID, metricCode string, periodType string, from, to time.Time) ([]analytics.PercentileResult, error) {
	resourceID, err := r.ResolveResourceID(ctx, resourceUID)
	if err != nil {
		return nil, err
	}
	db := r.db.WithContext(ctx).
		Table(database.TableName(r.db, "feat", "percentile_statistic")).
		Where("resource_id = ? AND period_type = ? AND metric_code = ?", resourceID, periodType, metricCode).
		Scopes(periodWindow(from, to)).
		Order("period_start_utc ASC, percentile ASC")

	var rows []percentileStatRow
	if err := db.Scan(&rows).Error; err != nil {
		return nil, err
	}
	out := make([]analytics.PercentileResult, 0, len(rows))
	for _, row := range rows {
		out = append(out, analytics.PercentileResult{
			ResourceUID:       resourceUID,
			PeriodType:        row.PeriodType,
			PeriodStartUTC:    row.PeriodStartUTC.UTC(),
			MetricCode:        row.MetricCode,
			Percentile:        row.Percentile,
			Value:             row.Value,
			Method:            row.Method,
			ObservationCount:  row.ObservationCount,
			SourceGranularity: row.SourceGranularity,
			ComputedAt:        row.ComputedAt.UTC(),
		})
	}
	return out, nil
}

// ---- FeatureSnapshot ----

func (r *AnalyticsRepository) WriteFeatureSnapshots(ctx context.Context, resourceID int64, snaps []analytics.FeatureSnapshotRow) (int, error) {
	if len(snaps) == 0 {
		return 0, nil
	}
	now := time.Now().UTC()
	rows := make([]featureSnapshotRow, 0, len(snaps))
	for _, s := range snaps {
		rows = append(rows, featureSnapshotRow{
			ResourceID:         resourceID,
			PeriodType:         s.PeriodType,
			PeriodStartUTC:     s.PeriodStartUTC,
			PeriodEndUTC:       s.PeriodEndUTC,
			SKUID:              s.SKUID,
			ConfigSnapshotID:   s.ConfigSnapshotID,
			ComputeModel:       s.ComputeModel,
			CapacityVCores:     s.CapacityVCores,
			CPUAvg:             featureMetricFloat(s, "cpu_avg", s.CPUAvg),
			CPUP50:             s.CPUP50,
			CPUP95:             s.CPUP95,
			CPUP99:             s.CPUP99,
			CPUMax:             featureMetricFloat(s, "cpu_max", s.CPUMax),
			CPUSlope:           featureMetricFloat(s, "cpu_slope", s.CPUSlope),
			DataIOAvg:          featureMetricFloat(s, "data_io_avg", s.DataIOAvg),
			DataIOP95:          s.DataIOP95,
			LogWriteAvg:        featureMetricFloat(s, "log_write_avg", s.LogWriteAvg),
			LogWriteP95:        s.LogWriteP95,
			SessionsAvg:        featureMetricFloat(s, "sessions_avg", s.SessionsAvg),
			SessionsP95:        s.SessionsP95,
			WorkersAvg:         featureMetricFloat(s, "workers_avg", s.WorkersAvg),
			StorageUsedPct:     featureMetricFloat(s, "storage_used_pct", s.StorageUsedPct),
			StorageUsedBytes:   featureMetricInt64(s, "storage_used_bytes", s.StorageUsedBytes),
			StorageGrowthBytes: featureMetricFloat(s, "storage_growth_bytes", s.StorageGrowthBytes),
			IsPeakHour:         s.IsPeakHour,
			DayOfWeek:          s.DayOfWeek,
			HourOfDay:          s.HourOfDay,
			WorkloadIntensity:  featureMetricFloat(s, "workload_intensity", s.WorkloadIntensity),
			WorkloadRunID:      s.WorkloadRunID,
			DeadlockCount:      featureMetricInt(s, "deadlock_count", s.DeadlockCount),
			LatencyP95Ms:       s.LatencyP95Ms,
			ComputedAt:         now,
		})
	}
	result := r.db.WithContext(ctx).
		Clauses(clause.OnConflict{
			Columns: []clause.Column{
				{Name: "resource_id"}, {Name: "period_type"}, {Name: "period_start_utc"},
			},
			DoUpdates: clause.AssignmentColumns([]string{
				"period_end_utc", "sku_id", "config_snapshot_id", "compute_model", "capacity_vcores",
				"cpu_avg", "cpu_p50", "cpu_p95", "cpu_p99", "cpu_max", "cpu_slope",
				"data_io_avg", "data_io_p95", "log_write_avg", "log_write_p95",
				"sessions_avg", "sessions_p95", "workers_avg", "storage_used_pct",
				"storage_used_bytes", "storage_growth_bytes", "is_peak_hour",
				"day_of_week", "hour_of_day", "workload_intensity", "workload_run_id",
				"deadlock_count", "latency_p95_ms", "computed_at",
			}),
		}).
		Table(database.TableName(r.db, "feat", "feature_snapshot")).
		Create(&rows)
	if result.Error != nil {
		return 0, result.Error
	}
	return int(result.RowsAffected), nil
}

func (r *AnalyticsRepository) FeatureSnapshot(ctx context.Context, resourceUID uuid.UUID, periodType string, from, to time.Time, limit int) ([]analytics.FeatureSnapshotRow, error) {
	resourceID, err := r.ResolveResourceID(ctx, resourceUID)
	if err != nil {
		return nil, err
	}
	if limit <= 0 {
		limit = 1000
	}
	if limit > 10000 {
		limit = 10000
	}
	db := r.db.WithContext(ctx).
		Table(database.TableName(r.db, "feat", "feature_snapshot")).
		Where("resource_id = ? AND period_type = ?", resourceID, periodType).
		Scopes(periodWindow(from, to)).
		Order("period_start_utc ASC").
		Limit(limit)

	var rows []featureSnapshotRow
	if err := db.Scan(&rows).Error; err != nil {
		return nil, err
	}
	out := make([]analytics.FeatureSnapshotRow, 0, len(rows))
	for _, row := range rows {
		out = append(out, analytics.FeatureSnapshotRow{
			ResourceUID:        resourceUID,
			PeriodType:         row.PeriodType,
			PeriodStartUTC:     row.PeriodStartUTC.UTC(),
			PeriodEndUTC:       row.PeriodEndUTC.UTC(),
			SKUID:              row.SKUID,
			ConfigSnapshotID:   row.ConfigSnapshotID,
			ComputeModel:       row.ComputeModel,
			CapacityVCores:     row.CapacityVCores,
			CPUAvg:             valueOrZero(row.CPUAvg),
			CPUP50:             row.CPUP50,
			CPUP95:             row.CPUP95,
			CPUP99:             row.CPUP99,
			CPUMax:             valueOrZero(row.CPUMax),
			CPUSlope:           valueOrZero(row.CPUSlope),
			DataIOAvg:          valueOrZero(row.DataIOAvg),
			DataIOP95:          row.DataIOP95,
			LogWriteAvg:        valueOrZero(row.LogWriteAvg),
			LogWriteP95:        row.LogWriteP95,
			SessionsAvg:        valueOrZero(row.SessionsAvg),
			SessionsP95:        row.SessionsP95,
			WorkersAvg:         valueOrZero(row.WorkersAvg),
			StorageUsedPct:     valueOrZero(row.StorageUsedPct),
			StorageUsedBytes:   valueOrZero(row.StorageUsedBytes),
			StorageGrowthBytes: valueOrZero(row.StorageGrowthBytes),
			IsPeakHour:         row.IsPeakHour,
			DayOfWeek:          row.DayOfWeek,
			HourOfDay:          row.HourOfDay,
			WorkloadIntensity:  valueOrZero(row.WorkloadIntensity),
			WorkloadRunID:      row.WorkloadRunID,
			DeadlockCount:      valueOrZero(row.DeadlockCount),
			LatencyP95Ms:       row.LatencyP95Ms,
			AvailableMetrics:   featureSnapshotAvailableMetrics(row),
			ComputedAt:         row.ComputedAt.UTC(),
		})
	}
	return out, nil
}

// ---- Trend (cpu_slope, storage_growth_bytes live in feature_snapshot) ----

func (r *AnalyticsRepository) Trend(ctx context.Context, resourceUID uuid.UUID, from, to time.Time) ([]analytics.TrendResult, error) {
	resourceID, err := r.ResolveResourceID(ctx, resourceUID)
	if err != nil {
		return nil, err
	}
	type trendRow struct {
		PeriodStartUTC time.Time
		CPUSlope       *float64
		ComputedAt     time.Time
	}
	var rows []trendRow
	err = r.db.WithContext(ctx).
		Table(database.TableName(r.db, "feat", "feature_snapshot")).
		Where("resource_id = ? AND period_type = '1h'", resourceID).
		Scopes(periodWindow(from, to)).
		Select("period_start_utc, cpu_slope, computed_at").
		Order("period_start_utc ASC").
		Scan(&rows).Error
	if err != nil {
		return nil, err
	}
	out := make([]analytics.TrendResult, 0, len(rows))
	for _, row := range rows {
		if row.CPUSlope == nil {
			continue
		}
		out = append(out, analytics.TrendResult{
			ResourceUID: resourceUID,
			MetricCode:  "cpu_avg",
			WindowStart: row.PeriodStartUTC.UTC(),
			WindowEnd:   row.PeriodStartUTC.UTC().Add(time.Hour),
			Slope:       *row.CPUSlope,
			ComputedAt:  row.ComputedAt.UTC(),
		})
	}
	return out, nil
}

// ---- WorkloadPattern ----

func (r *AnalyticsRepository) WorkloadPattern(ctx context.Context, resourceUID uuid.UUID, from, to time.Time) (analytics.WorkloadPattern, error) {
	resourceID, err := r.ResolveResourceID(ctx, resourceUID)
	if err != nil {
		return analytics.WorkloadPattern{}, err
	}
	type patternRow struct {
		HourOfDay         *int
		IsPeakHour        *bool
		WorkloadIntensity *float64
		WorkloadRunID     *int64
	}
	var rows []patternRow
	err = r.db.WithContext(ctx).
		Table(database.TableName(r.db, "feat", "feature_snapshot")).
		Where("resource_id = ? AND period_type = '1h'", resourceID).
		Scopes(periodWindow(from, to)).
		Select("hour_of_day, is_peak_hour, workload_intensity, workload_run_id").
		Order("period_start_utc ASC").
		Scan(&rows).Error
	if err != nil {
		return analytics.WorkloadPattern{}, err
	}

	// Aggregate: peak hours = hours where is_peak_hour=true
	peakHours := []int{}
	var totalIntensity float64
	intensityCount := 0
	peakDataAvailable := false
	var runID *int64
	for _, row := range rows {
		if row.IsPeakHour != nil && row.HourOfDay != nil {
			peakDataAvailable = true
			if *row.IsPeakHour {
				peakHours = append(peakHours, *row.HourOfDay)
			}
		}
		if row.WorkloadIntensity != nil {
			totalIntensity += *row.WorkloadIntensity
			intensityCount++
		}
		if row.WorkloadRunID != nil {
			runID = row.WorkloadRunID
		}
	}

	// Simple peak frequency: number of distinct peak hours / days in window
	days := int(to.Sub(from).Hours() / 24)
	if days == 0 {
		days = 1
	}
	peakFreq := float64(len(peakHours)) / float64(days)

	// Intensity band is available only when Analytics has measured intensity.
	var band string
	if intensityCount > 0 {
		avgIntensity := totalIntensity / float64(intensityCount)
		if avgIntensity < 1000 {
			band = "low"
		} else if avgIntensity < 5000 {
			band = "medium"
		} else {
			band = "high"
		}
	}

	availableMetrics := make([]string, 0, 3)
	if peakDataAvailable {
		availableMetrics = append(availableMetrics, "peak_hours", "peak_frequency")
	}
	if intensityCount > 0 {
		availableMetrics = append(availableMetrics, "intensity_band")
	}
	return analytics.WorkloadPattern{
		ResourceUID:      resourceUID,
		WindowStart:      from,
		WindowEnd:        to,
		PeakHours:        peakHours,
		PeakFrequency:    peakFreq,
		AvgPeakDuration:  1.0, // shortcut: assume 1h peaks
		IntensityBand:    band,
		WorkloadRunID:    runID,
		AvailableMetrics: availableMetrics,
		ComputedAt:       time.Now().UTC(),
	}, nil
}

// ---- CapacityAnalysis / CostAnalysis / DESComponents (opt.efficiency_score) ----

func (r *AnalyticsRepository) WriteEfficiencyScore(ctx context.Context, resourceID int64, comp analytics.DESComponents) (int64, error) {
	row := efficiencyScoreRow{
		ResourceID:        resourceID,
		PeriodType:        comp.PeriodType,
		PeriodStartUTC:    comp.PeriodStartUTC,
		CapacityE:         comp.CapacityE,
		CostE:             comp.CostE,
		PerformanceE:      comp.PerformanceE,
		WeightCapacity:    1.0 / 3.0,
		WeightCost:        1.0 / 3.0,
		WeightPerformance: 1.0 / 3.0,
		WeightsVersion:    comp.WeightsVersion,
		DESScore:          (comp.CapacityE + comp.CostE + comp.PerformanceE) / 3.0,
		ComputedAt:        time.Now().UTC(),
	}
	result := r.db.WithContext(ctx).
		Clauses(clause.OnConflict{
			Columns: []clause.Column{
				{Name: "resource_id"}, {Name: "period_type"}, {Name: "period_start_utc"}, {Name: "weights_version"},
			},
			DoUpdates: clause.AssignmentColumns([]string{
				"capacity_e", "cost_e", "performance_e", "weight_capacity", "weight_cost",
				"weight_performance", "des_score", "computed_at",
			}),
		}).
		Table(database.TableName(r.db, "opt", "efficiency_score")).
		Create(&row)
	if result.Error != nil {
		return 0, result.Error
	}
	return result.RowsAffected, nil
}

func (r *AnalyticsRepository) readEfficiencyScore(ctx context.Context, resourceID int64, periodType string, periodStart time.Time, weightsVersion string) (analytics.DESComponents, error) {
	var row efficiencyScoreRow
	err := r.db.WithContext(ctx).
		Table(database.TableName(r.db, "opt", "efficiency_score")).
		Where("resource_id = ? AND period_type = ? AND period_start_utc = ? AND weights_version = ?",
			resourceID, periodType, periodStart, weightsVersion).
		First(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return analytics.DESComponents{}, analytics.NewError(analytics.CodeNotFound, "efficiency score not found", analytics.ErrNotFound)
	}
	if err != nil {
		return analytics.DESComponents{}, err
	}
	return analytics.DESComponents{
		ResourceUID:    uuid.Nil, // filled by caller
		PeriodType:     row.PeriodType,
		PeriodStartUTC: row.PeriodStartUTC,
		CapacityE:      row.CapacityE,
		CostE:          row.CostE,
		PerformanceE:   row.PerformanceE,
		WeightsVersion: row.WeightsVersion,
		ComputedAt:     row.ComputedAt,
	}, nil
}

func (r *AnalyticsRepository) CapacityAnalysis(ctx context.Context, resourceUID uuid.UUID, periodType string, periodStart time.Time) (analytics.CapacityAnalysis, error) {
	resourceID, err := r.ResolveResourceID(ctx, resourceUID)
	if err != nil {
		return analytics.CapacityAnalysis{}, err
	}
	// Derive capacity from observed feature snapshots; reading the stored DES
	// score here would deadlock with ComputeDESComponents (it calls this).
	// A 1d request aggregates the real 1h snapshots of that day.
	query := r.db.WithContext(ctx).
		Table(database.TableName(r.db, "feat", "feature_snapshot")).
		Where("resource_id = ?", resourceID)
	if periodType == "1d" {
		query = query.Where("period_type = '1h' AND period_start_utc >= ? AND period_start_utc < ?",
			periodStart, periodStart.Add(24*time.Hour))
	} else {
		query = query.Where("period_type = ? AND period_start_utc = ?", periodType, periodStart)
	}
	var snaps []featureSnapshotRow
	if err := query.Find(&snaps).Error; err != nil {
		return analytics.CapacityAnalysis{}, err
	}
	if len(snaps) == 0 {
		return analytics.CapacityAnalysis{}, analytics.NewError(analytics.CodeNotFound,
			"feature snapshot not found for capacity analysis", analytics.ErrNotFound)
	}
	peak := 0.0
	var currentVCores float64
	for _, snap := range snaps {
		if snap.CPUMax != nil && *snap.CPUMax > peak {
			peak = *snap.CPUMax
		}
		if snap.CPUAvg != nil && *snap.CPUAvg > peak {
			peak = *snap.CPUAvg
		}
		if snap.CapacityVCores != 0 {
			currentVCores = snap.CapacityVCores
		}
	}
	capacityE := 1 - peak/100
	if capacityE < 0 {
		capacityE = 0
	}
	if capacityE > 1 {
		capacityE = 1
	}
	return analytics.CapacityAnalysis{
		ResourceUID:       resourceUID,
		PeriodType:        periodType,
		PeriodStartUTC:    periodStart,
		CurrentVCores:     currentVCores,
		HeadroomPct:       100 - peak,
		PeakUtilization:   peak,
		GrowthRateVCores:  0,
		RecommendedVCores: 0,
		CapacityE:         capacityE,
		ComputedAt:        time.Now().UTC(),
	}, nil
}

func (r *AnalyticsRepository) CostAnalysis(ctx context.Context, resourceUID uuid.UUID, from, to time.Time) (analytics.CostAnalysis, error) {
	if _, err := r.ResolveResourceID(ctx, resourceUID); err != nil {
		return analytics.CostAnalysis{}, err
	}
	// We don't store cost analysis persistently; compute on the fly from cost_daily.
	// This is a shortcut; upgrade: persist CostAnalysis row.
	return analytics.CostAnalysis{
		ResourceUID:       resourceUID,
		PeriodStartUTC:    from,
		PeriodEndUTC:      to,
		ActualMonthlyCost: 0,
		CostPerVCore:      0,
		ProjectedMonthly:  0,
		SavingsVsCurrent:  0,
		CostE:             0,
		ComputedAt:        time.Now().UTC(),
	}, nil
}

func (r *AnalyticsRepository) DESComponents(ctx context.Context, resourceUID uuid.UUID, periodType string, periodStart time.Time) (analytics.DESComponents, error) {
	resourceID, err := r.ResolveResourceID(ctx, resourceUID)
	if err != nil {
		return analytics.DESComponents{}, err
	}
	return r.readEfficiencyScore(ctx, resourceID, periodType, periodStart, "v1_equal")
}

// ---- TrainingDataset ----

func (r *AnalyticsRepository) WriteTrainingDataset(ctx context.Context, spec analytics.TrainingDatasetSpec) (int64, error) {
	featureCodesJSON, _ := json.Marshal(spec.FeatureCodes)
	splitStrategyJSON, _ := json.Marshal(spec.SplitStrategy)

	row := trainingDatasetRow{
		Name:           spec.Name,
		Version:        spec.Version,
		ResourceScope:  spec.ResourceScope,
		PeriodStartUTC: spec.PeriodStartUTC,
		PeriodEndUTC:   spec.PeriodEndUTC,
		PeriodType:     spec.PeriodType,
		FeatureCodes:   string(featureCodesJSON),
		TargetColumn:   spec.TargetColumn,
		SplitStrategy:  string(splitStrategyJSON),
		DatasetHash:    spec.DatasetHash,
		CreatedBy:      spec.CreatedBy,
		CreatedAt:      time.Now().UTC(),
	}
	result := r.db.WithContext(ctx).
		Clauses(clause.OnConflict{DoNothing: true}).
		Table(database.TableName(r.db, "ml", "training_dataset")).
		Create(&row)
	if result.Error != nil {
		return 0, result.Error
	}
	return row.DatasetID, nil
}

func (r *AnalyticsRepository) TrainingDataset(ctx context.Context, name string, version int) (analytics.TrainingDatasetSpec, error) {
	var row trainingDatasetRow
	err := r.db.WithContext(ctx).
		Table(database.TableName(r.db, "ml", "training_dataset")).
		Where("name = ? AND version = ?", name, version).
		First(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return analytics.TrainingDatasetSpec{}, analytics.NewError(analytics.CodeNotFound, "training dataset not found", analytics.ErrNotFound)
	}
	if err != nil {
		return analytics.TrainingDatasetSpec{}, err
	}
	var featureCodes []string
	_ = json.Unmarshal([]byte(row.FeatureCodes), &featureCodes)
	var splitStrategy map[string]any
	_ = json.Unmarshal([]byte(row.SplitStrategy), &splitStrategy)
	return analytics.TrainingDatasetSpec{
		DatasetID:      row.DatasetID,
		Name:           row.Name,
		Version:        row.Version,
		ResourceScope:  row.ResourceScope,
		PeriodStartUTC: row.PeriodStartUTC,
		PeriodEndUTC:   row.PeriodEndUTC,
		PeriodType:     row.PeriodType,
		FeatureCodes:   featureCodes,
		TargetColumn:   row.TargetColumn,
		SplitStrategy:  splitStrategy,
		DatasetHash:    row.DatasetHash,
		CreatedBy:      row.CreatedBy,
		CreatedAt:      row.CreatedAt,
	}, nil
}

// computeDatasetHash generates a deterministic hash for the dataset content.
func computeDatasetHash(spec analytics.TrainingDatasetSpec) string {
	h := sha256.New()
	h.Write([]byte(fmt.Sprintf("%s|%d|%s|%s|%s|%s|%s",
		spec.Name, spec.Version, spec.ResourceScope,
		spec.PeriodStartUTC, spec.PeriodEndUTC, spec.TargetColumn,
		strings.Join(spec.FeatureCodes, ","))))
	return hex.EncodeToString(h.Sum(nil))
}

// ---- Forecasts (contract.v_forecast) ----

func (r *AnalyticsRepository) Forecasts(ctx context.Context, resourceUID uuid.UUID, targetMetric string, from, to time.Time) ([]analytics.ForecastResponse, error) {
	// contract.v_forecast exposes resource_uid only; resource_id is internal to cco_data.
	db := r.db.WithContext(ctx).
		Table(database.TableName(r.db, "contract", "v_forecast")).
		Where("resource_uid = ?", resourceUID)
	if targetMetric != "" {
		db = db.Where("target_metric = ?", targetMetric)
	}
	db = db.Scopes(periodWindow(from, to)).Order("period_start_utc ASC, horizon_steps ASC")

	var rows []forecastRow
	if err := db.Scan(&rows).Error; err != nil {
		return nil, err
	}
	out := make([]analytics.ForecastResponse, 0, len(rows))
	for _, row := range rows {
		out = append(out, analytics.ForecastResponse{
			ForecastUID:    row.ForecastUID,
			ModelVersionID: row.ModelVersionID,
			ResourceUID:    resourceUID,
			TargetMetric:   row.TargetMetric,
			HorizonSteps:   row.HorizonSteps,
			StepUnit:       row.StepUnit,
			PeriodStartUTC: row.PeriodStartUTC.UTC(),
			YPred:          row.YPred,
			YLower:         row.YLower,
			YUpper:         row.YUpper,
			Alpha:          row.Alpha,
			GeneratedAt:    row.GeneratedAt.UTC(),
		})
	}
	return out, nil
}

// ---- Model versions (ML management) ----

type modelVersionRow struct {
	ModelVersionID int64
	TrainingRunID  *int64
	ModelName      string
	Version        int
	Framework      *string
	Stage          string
	Params         *string
	MetricsSummary *string
	PromotedAt     *time.Time
	CreatedAt      time.Time
	Algorithm      *string
}

// ListModels returns model versions from ml.model_version (leaderboard).
func (r *AnalyticsRepository) ListModels(ctx context.Context) ([]modelVersionRow, error) {
	var rows []modelVersionRow
	err := r.db.WithContext(ctx).
		Table(database.TableName(r.db, "ml", "model_version") + " mv").
		Select(`
			mv.model_version_id, mv.training_run_id, mv.model_name, mv.version,
			mv.framework, mv.stage, mv.params, mv.metrics_summary,
			mv.promoted_at, mv.created_at, tr.algorithm
		`).
		Joins("left join ml.training_run tr on tr.training_run_id = mv.training_run_id").
		Order("mv.model_name, mv.version").
		Scan(&rows).Error
	if err != nil {
		return nil, err
	}
	return rows, nil
}
