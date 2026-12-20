package test

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/analytics"
	ar "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/analytics/repositories"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/data"
	dr "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/data/repositories"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam/middleware"
	rec "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/recommendation"
	ra "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/recommendation/adapters"
	rr "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/recommendation/repositories"
	reports "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/reporting/adapters"
	"github.com/google/uuid"
)

type fixtureToken struct{ iam.IdentityContext }
type fixtureRoles struct{ iam.IdentityRepository }

func (fixtureRoles) ListUserRolesByUser(context.Context, uuid.UUID) ([]iam.UserRoleDTO, error) {
	return []iam.UserRoleDTO{{RoleID: 1}}, nil
}
func (fixtureRoles) FindRoleByID(context.Context, int16) (iam.RoleDTO, error) {
	return iam.RoleDTO{RoleCode: "platform_admin"}, nil
}
func (fixtureRoles) FindMembership(context.Context, uuid.UUID, uuid.UUID) (iam.MembershipDTO, error) {
	return iam.MembershipDTO{MembershipRole: "owner", Status: "active"}, nil
}
func (fixtureRoles) CheckUserProjectAccess(context.Context, uuid.UUID, uuid.UUID) (bool, error) {
	return true, nil
}
func (fixtureRoles) FindProjectByID(context.Context, uuid.UUID) (iam.ProjectDTO, error) {
	return iam.ProjectDTO{OrganizationID: uuid.New()}, nil
}
func (f fixtureToken) Validate(context.Context, string) (iam.IdentityContext, error) {
	return f.IdentityContext, nil
}

func adminAuth(user, org uuid.UUID) *middleware.AuthMiddleware {
	return middleware.NewAuthMiddleware(fixtureToken{iam.IdentityContext{UserID: user, OrgID: org, OrgRole: "owner", SystemRoles: []string{"platform_admin"}, TokenExpiresAt: time.Now().Add(time.Hour).UnixMilli()}}, fixtureRoles{})
}

func api(t *testing.T, m http.Handler, method, path, body string, status int) string {
	t.Helper()
	r := httptest.NewRequest(method, "/api/v1/"+path, strings.NewReader(body))
	r.Header.Set("Authorization", "Bearer fixture")
	r.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	m.ServeHTTP(w, r)
	if w.Code != status || (status != 204 && !json.Valid(w.Body.Bytes())) {
		t.Errorf("%s %s expected %d, got %d: %.240s", method, path, status, w.Code, w.Body.String())
	}
	return w.Body.String()
}

func TestAnalyticsHTTP(t *testing.T) {
	db := openAcqDataDB(t)
	ctx := t.Context()
	must := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	must(ar.MigrateAnalyticsTables(db))
	d := dr.NewDataRepository(db)
	a := ar.NewAnalyticsRepository(db)
	uid := uuid.New()
	id, err := d.EnsureResource(ctx, data.ResourceRef{ResourceUID: uid, AzureResourceID: "/db/test", SubscriptionID: "s", ServerName: "server", DatabaseName: "db", ResourceGroup: "rg", RegionCode: "eastus"})
	must(err)
	start := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	var points []data.Metric
	for _, code := range strings.Fields("cpu_percent data_io_percent log_write_percent storage_percent storage_used_bytes sessions_percent workers_percent deadlock") {
		for i := range 6 {
			v := float64(20 + i*10)
			points = append(points, data.Metric{MetricCode: code, TimestampUTC: start.Add(time.Duration(i) * 30 * time.Minute), IntervalSeconds: 60, AvgValue: &v})
		}
	}
	_, err = d.WriteMetricReadings(ctx, id, points)
	must(err)
	cores := 4.0
	_, err = d.UpsertConfigSnapshot(ctx, data.ConfigurationSnapshot{ResourceUID: uid, CapacityVCores: &cores})
	must(err)
	m := http.NewServeMux()
	auth := adminAuth(uuid.New(), uuid.New())
	perm := iam.NewPermissionEngine(nil)
	analytics.RegisterRoutes(m, analytics.NewService(a, d, d, d, nil, 1), auth, perm)
	data.RegisterRoutes(m, data.NewService(d), auth, perm)
	u := uid.String()
	resource := "resource_uid=" + u + "&metric_code=cpu_percent"
	window := resource + "&from=2026-01-01T00:00:00Z&to=2026-01-01T03:00:00Z"
	query := window + "&period_start=2026-01-01T00:00:00Z&limit=20"
	prefix := `{"resource_uid":"` + u + `","metric_code":"cpu_percent"`
	from := prefix + `,"from":"2026-01-01T00:00:00Z"`
	body := from + `,"to":"2026-01-01T03:00:00Z","period_start":"2026-01-01T00:00:00Z"}`
	for _, name := range strings.Fields("percentiles snapshots trends patterns capacity costs des datasets forecasts") {
		path := "analytics/" + name
		api(t, m, "POST", path, "{", 400)
		if name == "datasets" || name == "forecasts" {
			continue
		}
		api(t, m, "POST", path, "{}", 400)
		api(t, m, "POST", path, prefix+"}", 400)
		api(t, m, "GET", path, "", 400)
		if name != "capacity" && name != "des" {
			api(t, m, "POST", path, from+"}", 400)
			api(t, m, "GET", path+"?"+resource+"&from=x", "", 400)
			api(t, m, "GET", path+"?"+resource+"&to=x", "", 400)
		} else {
			api(t, m, "GET", path+"?"+resource+"&period_start=x", "", 400)
		}
		missing := uuid.New().String()
		api(t, m, "GET", path+"?"+strings.Replace(query, u, missing, 1), "", 404)
		payload := body
		if name == "des" {
			payload = `{"resource_uid":"` + u + `","period_start":"2026-01-01T00:00:00Z"}`
		}
		api(t, m, "POST", path, strings.Replace(payload, u, missing, 1), 404)
		if name == "des" {
			_, err = a.WriteEfficiencyScore(ctx, id, analytics.DESComponents{PeriodStartUTC: start, PeriodType: "1d", WeightsVersion: "v1_equal", CapacityE: 0.7})
			must(err)
		}
		api(t, m, "POST", path, payload, 200)
		api(t, m, "GET", path+"?"+query, "", 200)
	}
	snaps, err := a.FeatureSnapshot(ctx, uid, "1h", start, start.Add(3*time.Hour), 10)
	must(err)
	if len(snaps) != 3 || snaps[0].CPUAvg+snaps[1].CPUAvg+snaps[2].CPUAvg != 135 {
		t.Errorf("incorrect hourly aggregates: %+v", snaps)
	}
	api(t, m, "POST", "analytics/datasets", `{"name":"test","version":1,"target_column":"cpu","feature_codes":["cpu_avg"]}`, 200)
	api(t, m, "GET", "analytics/datasets?name=test&version=1", "", 200)
	api(t, m, "POST", "analytics/forecasts", `{"resource_uid":"`+u+`","target_metric":"cpu","horizon_steps":1}`, 503)
	api(t, m, "GET", "analytics/forecasts", "", 400)
	must(db.Exec(`CREATE TABLE v_forecast(resource_uid text, forecast_uid text, target_metric text, period_start_utc datetime, horizon_steps integer, y_pred real)`).Error)
	must(db.Exec(`INSERT INTO v_forecast VALUES (?,?,?,?,?,?)`, u, uuid.NewString(), "cpu_avg", start, 1, 27.5).Error)
	api(t, m, "GET", "analytics/forecasts?"+query+"&target_metric=cpu_avg", "", 200)
	end := start.Add(3 * time.Hour)
	reader := ra.NewAnalyticsReader(a)
	features, err := reader.FeatureSnapshot(ctx, uid, "1h", start, end, 10)
	must(err)
	if len(features) != 3 {
		t.Fatal(features)
	}
	pct, err := reader.PercentileStatistic(ctx, uid, "cpu_percent", "1h", start, end)
	must(err)
	if len(pct) == 0 {
		t.Fatal("missing percentiles")
	}
	_, err = reader.Trend(ctx, uid, start, end)
	must(err)
	_, err = reader.WorkloadPattern(ctx, uid, start, end)
	must(err)
	_, err = reader.CapacityAnalysis(ctx, uid, "1d", start)
	must(err)
	_, err = reader.CostAnalysis(ctx, uid, start, end)
	must(err)
	_, err = reader.DESComponents(ctx, uid, "1d", start)
	must(err)
	forecasts, err := reader.Forecasts(ctx, uid, "cpu_avg", start, end)
	must(err)
	if len(forecasts) != 1 {
		t.Fatal(forecasts)
	}
	report, err := reports.NewAnalyticsReportReader(a).BuildReportData(ctx, uid, start, end)
	must(err)
	if len(report.Metrics) < 3 || len(report.Forecasts) != 1 || len(report.Evidence) == 0 {
		t.Fatal("incomplete analytical report")
	}
	readers := ra.NewDataReaders(d, d, d, d, d)
	cfg, err := readers.LatestConfigSnapshot(ctx, uid)
	must(err)
	if cfg == nil {
		t.Fatal("missing configuration")
	}
	_, err = readers.Costs(ctx, uid, start, end, 20)
	must(err)
	_, err = readers.ListSKUs(ctx, *cfg, true)
	must(err)
	must(rr.MigrateRecommendationTables(db))
	repo := rr.NewRecommendationRepository(db)
	engine, err := rec.NewEngine(rec.Dependencies{PolicyEvaluator: ra.NewPolicyEvaluator(), PolicyRepository: repo, Repository: repo, Analytics: reader, Forecasts: reader, Costs: readers, Configurations: readers, ResourceContext: readers, Prices: readers, SKUs: readers})
	must(err)
	rec.RegisterRoutes(m, engine, auth, perm)
	const root = "recommendations"
	for _, suffix := range []string{"?limit=501", "?offset=-1", "?status=bad", "?resource_uid=bad", "/scenarios", "/scenarios?resource_uid=" + u + "&limit=21", "/bad/evidence"} {
		api(t, m, "GET", root+suffix, "", 400)
	}
	api(t, m, "GET", root+"/scenarios?resource_uid="+u+"&limit=1", "", 200)
	api(t, m, "GET", root+"?resource_uid="+u+"&limit=1&offset=0&status=proposed", "", 200)
	for _, suffix := range []string{"", "/evidence"} {
		api(t, m, "GET", root+"/"+u+suffix, "", 404)
	}
	api(t, m, "POST", root+"/"+u+"/evaluate", "", 404)
	for _, path := range []string{root, root + "/evaluate"} {
		for _, invalid := range []string{"{", "{}", `{"resource_uid":"` + u + `"}`, `{"resource_uid":"` + u + `","policy_uid":"` + u + `"}`, `{"resource_uid":"` + u + `","policy_uid":"` + u + `","from":"2026-01-01T00:00:00Z"}`} {
			api(t, m, "POST", path, invalid, 400)
		}
		request := `{"resource_uid":"` + u + `","policy_uid":"` + u + `","from":"2026-01-01T00:00:00Z","to":"2026-01-02T00:00:00Z","currency":"usd","horizon_days":30}`
		api(t, m, "POST", path, request, 404)
	}
	api(t, m, "GET", "analytics/snapshots?"+window+"&limit=-1", "", 400)
	for _, name := range strings.Fields("metrics costs config-snapshots coverage top-operations wait-categories") {
		path := "data/" + name
		api(t, m, "GET", path, "", 400)
		for _, suffix := range []string{"&from=x", "&to=x"} {
			api(t, m, "GET", path+"?"+resource+suffix, "", 400)
		}
		if name != "coverage" && name != "wait-categories" {
			api(t, m, "GET", path+"?"+window+"&limit=-2", "", 400)
		}
		api(t, m, "GET", path+"?"+query, "", 200)
	}
	charge := uuid.NewString()
	record := data.CostRecord{ResourceUID: &uid, ScopeType: "subscription", ScopeName: "s", ServiceName: "SQL", ProviderCode: "azure", UsageDate: start, Currency: "USD", SourceChargeID: &charge, PreTaxCost: 17}
	for range 2 {
		_, err = d.UpsertCostDaily(ctx, []data.CostRecord{record})
		must(err)
	}
	scope := "data/costs?scope_type=subscription&scope_name=s&from=2026-01-01T00:00:00Z&to=2026-01-03T00:00:00Z"
	var costs []data.CostRecord
	must(json.Unmarshal([]byte(api(t, m, "GET", scope, "", 200)), &costs))
	if len(costs) != 1 || costs[0].PreTaxCost != 17 || costs[0].ResourceUID == nil || *costs[0].ResourceUID != uid {
		t.Fatal(costs)
	}
	api(t, m, "GET", strings.Replace(scope, "subscription", "invalid", 1), "", 400)
	for _, suffix := range []string{"&min_coverage=bad", "&min_coverage=2", "&bucket=bad"} {
		api(t, m, "GET", "data/coverage?"+window+suffix, "", 400)
	}
	api(t, m, "GET", "data/coverage?"+window+"&bucket=1d&min_coverage=0.5", "", 200)
	for _, name := range strings.Fields("metrics costs config-snapshots coverage top-operations wait-categories") {
		api(t, m, "GET", "data/"+name+"?resource_uid=invalid", "", 400)
		if name != "config-snapshots" {
			api(t, m, "GET", "data/"+name+"?"+strings.Replace(window, "03:00:00", "00:00:00", 1), "", 400)
		}
	}
	// Fail the backing store after successful reads. A database error must
	// never look like a valid empty response.
	conn, err := db.DB()
	must(err)
	must(conn.Close())
	for _, name := range strings.Fields("data/metrics data/costs data/config-snapshots data/coverage data/top-operations data/wait-categories analytics/percentiles analytics/snapshots analytics/trends analytics/patterns analytics/capacity analytics/costs analytics/des analytics/forecasts recommendations recommendations/scenarios recommendations/policies") {
		api(t, m, "GET", name+"?"+query+"&target_metric=cpu_avg", "", 500)
	}
	for _, name := range strings.Fields("percentiles snapshots trends patterns capacity costs") {
		api(t, m, "POST", "analytics/"+name, body, 500)
	}
}
