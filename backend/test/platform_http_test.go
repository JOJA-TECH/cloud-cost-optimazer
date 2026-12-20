package test

import (
	"encoding/json"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/acquisition"
	aq "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/acquisition/adapters"
	targets "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/acquisition/repositories"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/audit"
	aa "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/audit/adapters"
	ar "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/audit/repositories"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/cloud"
	ca "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/cloud/adapters"
	cr "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/cloud/repositories"
	dr "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/data/repositories"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam"
	ir "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam/repositories"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/jobs"
	rec "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/recommendation"
	ra "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/recommendation/adapters"
	reports "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/reporting/adapters"
	"github.com/google/uuid"
	"log/slog"
	"net/http"
	"strings"
	"testing"
	"time"
)

func TestDecisionAuditRoundTrip(t *testing.T) {
	db := openTestDB(t)
	check := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	service, err := audit.NewService(ar.NewAuditRepository(db), aa.NewSlogAuditLogger(slog.Default()))
	check(err)
	sink := ra.NewPersistentAuditSink(service, service, nil)
	ctx := iam.WithIdentityContext(t.Context(), iam.IdentityContext{UserID: uuid.New(), OrgID: uuid.New(), SystemRoles: []string{"platform_admin"}})
	uid := uuid.New()
	candidate := "GP"
	event := rec.DecisionAuditEvent{RecommendationUID: uid, ResourceUID: uuid.New(), PolicyUID: uuid.New(), PolicyVersion: 1, ScenarioUID: uuid.New(), AlgorithmVersion: "v1", Decision: "resize", Status: "proposed", Rationale: "low usage", EvidenceReferences: []string{"cpu"}, EvidenceCount: 1, SelectedCandidate: &candidate, RiskLevel: "low", RiskScore: 0.1, ConfidenceScore: 0.9, RequestID: uuid.NewString(), CorrelationID: uuid.NewString(), OperationID: uuid.NewString(), OccurredAt: time.Now().UTC()}
	check(sink.RecordDecision(t.Context(), event))
	check(sink.RecordEvent(t.Context(), rec.RecommendationAuditEvent{Action: "recommendation_viewed", ResourceType: "recommendation", RecommendationUID: uid, ScenarioUID: event.ScenarioUID, ResourceUID: event.ResourceUID, PolicyUID: event.PolicyUID, OccurredAt: time.Now().UTC(), Metadata: map[string]any{"source": "dashboard"}}))
	trace, err := service.GetRecommendationTrace(ctx, uid)
	check(err)
	if len(trace.DecisionTraces) != 1 || trace.DecisionTraces[0].Decision != "resize" {
		t.Fatal(trace)
	}
	reader := reports.NewAuditTraceReader(service)
	report, err := reader.GetRecommendationTrace(ctx, uid)
	check(err)
	if len(report.DecisionTraces) != 1 || len(report.Events) < 1 {
		t.Fatal(report)
	}
	if _, err = reader.GetRecommendationTrace(t.Context(), uid); err == nil {
		t.Fatal("missing report identity accepted")
	}
}

func TestCloudLoginSynchronization(t *testing.T) {
	db := openTestDB(t)
	org, user, project := uuid.New(), uuid.New(), uuid.New()
	seedOrgAndProject(t, db, org, user, project)
	t.Setenv("CCO_SYNC_TEST", "local")
	cfg := cloud.LoginSyncConfig{TenantID: "tenant", SubscriptionID: "sub", ClientID: "client", CredentialReference: "env:CCO_SYNC_TEST"}
	svc := cloud.NewService(cr.NewAccountRepository(db), cr.NewResourceRepository(db), cr.NewDataSourceRepository(db), ca.NewFakeAdapter(), ca.NewFakeAdapter())
	ctx := t.Context()
	for range 2 {
		if err := svc.SyncOnLogin(ctx, org, user, ir.NewProjectRepository(db), cfg); err != nil {
			t.Fatal(err)
		}
		bindings, err := svc.ListDataSources(ctx, org, &project)
		if err != nil || len(bindings) != 3 {
			t.Fatal(bindings, err)
		}
		other := uuid.New()
		if _, err = svc.ListDataSources(ctx, other, &project); err == nil {
			t.Fatal("cross-organization bindings exposed")
		}
		id := bindings[0].CloudAccountID
		if _, err = svc.GetAccount(ctx, other, id); err == nil {
			t.Fatal("cross-organization account exposed")
		}
		if _, err = svc.ListResources(ctx, other, id); err == nil {
			t.Fatal("cross-organization resources exposed")
		}
		if _, err = svc.SyncResources(ctx, other, id); err == nil {
			t.Fatal("cross-organization sync permitted")
		}
		if _, err = svc.ValidateAccount(ctx, other, id); err == nil {
			t.Fatal("cross-organization validation permitted")
		}
	}
}

func TestPlatformHTTP(t *testing.T) {
	db := openTestDB(t)
	org, user, project := uuid.New(), uuid.New(), uuid.New()
	seedOrgAndProject(t, db, org, user, project)
	auth, perm := adminAuth(user, org), iam.NewPermissionEngine(nil)
	m := http.NewServeMux()
	cloud.RegisterRoutes(m, cloud.NewService(cr.NewAccountRepository(db), cr.NewResourceRepository(db), cr.NewDataSourceRepository(db), ca.NewFakeAdapter(), ca.NewFakeAdapter()), auth, perm)
	if err := db.AutoMigrate(&jobs.Job{}); err != nil {
		t.Fatal(err)
	}
	jobs.RegisterRoutes(m, jobs.NewService(jobs.NewRepository(db)), auth, perm)
	log, err := audit.NewService(ar.NewAuditRepository(db), aa.NewSlogAuditLogger(slog.Default()))
	if err != nil {
		t.Fatal(err)
	}
	audit.RegisterRoutes(m, log, auth, perm)
	d := dr.NewDataRepository(openAcqDataDB(t))
	acquisition.RegisterRoutes(m, acquisition.NewService(targets.NewTargetRepository(db), d, d, aq.NewFakeMonitor(), aq.NewFakeDiagnostics(), aq.NewFakeQueryStore(), aq.NewFakeConfig(), aq.NewFakeCost(), aq.NewFakeSample(), acquisition.Config{}), auth, perm)
	get := func(path string, status int) string { t.Helper(); return api(t, m, "GET", path, "", status) }
	post := func(path, body string, status int) string { t.Helper(); return api(t, m, "POST", path, body, status) }
	for _, path := range strings.Fields("cloud-accounts resource-bindings jobs acquisitions/run") {
		post(path, "{", 400)
	}
	for _, path := range strings.Fields("cloud-accounts/x cloud-accounts/x/resources resource-bindings?project_id=x jobs/x jobs?project_id=x jobs?organization_id=x jobs?limit=-1 acquisitions/x acquisitions?limit=-1 acquisitions?resource_uid=x audit/events/x audit/correlations/x audit/resources/user/x/history") {
		get(path, 400)
	}
	for _, path := range strings.Fields("cloud-accounts/x/validate cloud-accounts/x/sync jobs resource-bindings") {
		post(path, "{}", 400)
	}
	for _, field := range strings.Fields("organization_id project_id") {
		post("jobs", `{"type":"report","`+field+`":"bad"}`, 400)
	}
	post("acquisitions/run", `{"resource_uid":"bad"}`, 400)
	for _, key := range strings.Fields("from to user_id organization_id entity_id correlation_id operation_id limit offset") {
		get("audit/events?"+key+"=bad", 400)
	}
	get("audit/events?from=2026-01-01T00:00:00Z&to=2026-01-03T00:00:00Z&limit=5&offset=0&user_id="+user.String(), 200)
	get("audit/correlations/"+org.String(), 200)
	get("audit/resources/user/"+user.String()+"/history", 200)
	t.Setenv("CCO_TEST_SECRET", "local-only")
	var account cloud.AccountDTO
	raw := post("cloud-accounts", `{"provider_code":"azure","display_name":"demo","subscription_id":"sub","tenant_id":"tenant","credential_reference":"env:CCO_TEST_SECRET"}`, 201)
	if err := json.Unmarshal([]byte(raw), &account); err != nil || account.CloudAccountID == uuid.Nil {
		t.Fatal(raw)
	}
	path := "cloud-accounts/" + account.CloudAccountID.String()
	get("cloud-accounts", 200)
	get(path, 200)
	post(path+"/validate", "", 200)
	post(path+"/sync", "", 200)
	var resources []cloud.ResourceAPIDTO
	if err := json.Unmarshal([]byte(get(path+"/resources", 200)), &resources); err != nil || len(resources) != 3 {
		t.Fatalf("resources: %v %v", resources, err)
	}
	var binding cloud.BindingDTO
	raw = post("resource-bindings", `{"cloud_account_id":"`+account.CloudAccountID.String()+`","project_id":"`+project.String()+`","data_resource_uid":"`+resources[0].ResourceUID.String()+`","display_name":"primary"}`, 201)
	if err := json.Unmarshal([]byte(raw), &binding); err != nil || binding.ResourceBindingID == uuid.Nil {
		t.Fatal(raw)
	}
	get("resource-bindings?project_id="+project.String(), 200)
	api(t, m, "PATCH", "resource-bindings/"+binding.ResourceBindingID.String(), `{"is_monitored":true}`, 200)
	get("acquisitions?limit=5", 200)
	var job struct{ ID uuid.UUID }
	raw = post("jobs", `{"type":"report","payload":{"format":"html"},"organization_id":"`+org.String()+`","project_id":"`+project.String()+`","schedule_in_sec":60}`, 201)
	if err := json.Unmarshal([]byte(raw), &job); err != nil || job.ID == uuid.Nil {
		t.Fatal(raw)
	}
	get("jobs?limit=5&organization_id="+org.String()+"&project_id="+project.String(), 200)
	path = "jobs/" + job.ID.String()
	get(path, 200)
	api(t, m, "DELETE", path, "", 200)
	if !strings.Contains(get(path, 200), "cancel") {
		t.Error("cancellation not persisted")
	}
	api(t, m, "DELETE", path, "", 422)
	missing := uuid.NewString()
	for _, route := range []string{"cloud-accounts/" + missing, "cloud-accounts/" + missing + "/resources", "jobs/" + missing, "audit/events/99999"} {
		get(route, 404)
	}
	for _, route := range []string{"cloud-accounts/" + missing + "/validate", "cloud-accounts/" + missing + "/sync"} {
		post(route, "", 404)
	}
	for _, body := range []string{"{", `{"is_monitored":"invalid"}`} {
		api(t, m, "PATCH", "resource-bindings/"+binding.ResourceBindingID.String(), body, 400)
	}
	api(t, m, "PATCH", "resource-bindings/bad", "{}", 400)
	api(t, m, "DELETE", "jobs/bad", "", 400)
	api(t, m, "DELETE", "jobs/"+missing, "", 404)
	post("acquisitions/run", `{"resource_uid":"`+missing+`"}`, 404)
	post("acquisitions/run", "{}", 200)
	conn, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	if err = conn.Close(); err != nil {
		t.Fatal(err)
	}
	for _, route := range []string{"cloud-accounts", "cloud-accounts/" + missing, "resource-bindings", "jobs", "jobs/" + missing, "audit/events", "audit/events/1", "audit/correlations/" + missing, "audit/resources/user/" + missing + "/history", "acquisitions"} {
		get(route, 500)
	}
}
