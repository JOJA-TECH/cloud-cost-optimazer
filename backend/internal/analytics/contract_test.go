package analytics

import (
	"encoding/json"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/google/uuid"
)

func TestDashboardJSONContract(t *testing.T) {
	resource, forecast := uuid.New(), uuid.New()
	start := time.Date(2026, 10, 1, 0, 0, 0, 0, time.UTC)
	for _, tc := range []struct {
		row  any
		want map[string]any
	}{
		{PercentileResult{ResourceUID: resource, PeriodStartUTC: start, Percentile: .95, Method: "not_available"},
			map[string]any{"period_start_utc": "2026-10-01T00:00:00Z", "percentile": .95, "value": nil, "method": "not_available"}},
		{TrendResult{ResourceUID: resource, WindowStart: start, MetricCode: "cpu_avg", Slope: -1},
			map[string]any{"window_start": "2026-10-01T00:00:00Z", "metric_code": "cpu_avg", "slope": -1.0, "r_squared_available": false}},
		{ForecastResponse{ResourceUID: resource, ForecastUID: forecast, YPred: 0, GeneratedAt: start},
			map[string]any{"forecast_uid": forecast.String(), "y_pred": 0.0, "y_lower": nil, "generated_at": "2026-10-01T00:00:00Z"}},
	} {
		w := httptest.NewRecorder()
		writeJSON(w, 200, []any{tc.row})
		var rows []map[string]any
		if err := json.Unmarshal(w.Body.Bytes(), &rows); err != nil || len(rows) != 1 {
			t.Fatalf("unexpected dashboard response: %s", w.Body)
		}
		tc.want["resource_uid"] = resource.String()
		for key, want := range tc.want {
			if got, ok := rows[0][key]; !ok || got != want {
				t.Errorf("%T: missing or incorrect %q: %s", tc.row, key, w.Body)
			}
		}
	}
}
