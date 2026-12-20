package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/acquisition"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/ai"
	pb "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/ai/forecast/v1"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/analytics"
	ar "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/analytics/repositories"
	dr "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/data/repositories"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam/middleware"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/jobs"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/platform/database"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/recommendation"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/reporting"
	"github.com/google/uuid"
)

type jobIdentity struct {
	iam.IdentityRepository
	org uuid.UUID
}

func (i jobIdentity) Validate(context.Context, string) (iam.IdentityContext, error) {
	return iam.IdentityContext{UserID: uuid.New(), OrgID: i.org, SystemRoles: []string{"platform_admin"}, TokenExpiresAt: time.Now().Add(time.Hour).UnixMilli()}, nil
}
func (jobIdentity) ListUserRolesByUser(context.Context, uuid.UUID) ([]iam.UserRoleDTO, error) {
	return nil, nil
}
func (jobIdentity) FindMembership(context.Context, uuid.UUID, uuid.UUID) (iam.MembershipDTO, error) {
	return iam.MembershipDTO{MembershipRole: "owner", Status: "active"}, nil
}

func TestJobSubmission(t *testing.T) {
	db, err := database.Open(database.Config{Driver: database.DriverSQLite, DSN: ":memory:", MaxOpenConns: 1})
	if err != nil {
		t.Fatal(err)
	}
	if err = db.AutoMigrate(&jobs.Job{}); err != nil {
		t.Fatal(err)
	}
	mux := http.NewServeMux()
	id := jobIdentity{org: uuid.New()}
	registerJobRoutes(mux, middleware.NewAuthMiddleware(id, id), iam.NewPermissionEngine(nil), jobs.NewService(jobs.NewRepository(db)))
	send := func(route, body string, status int) {
		t.Helper()
		r := httptest.NewRequest("POST", "/api/v1/jobs/"+route, strings.NewReader(body))
		r.Header.Set("Authorization", "Bearer test")
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, r)
		if w.Code != status || !json.Valid(w.Body.Bytes()) {
			t.Fatalf("%s %s: %d %s", route, body, w.Code, w.Body.String())
		}
	}
	uid := uuid.NewString()
	for _, route := range []string{"acquisition", "analytics", "recommendation"} {
		send(route, "{", 400)
		input := map[string]any{"resource_uid": uid}
		if route != "acquisition" {
			input["from"] = "2026-01-01T05:00:00+05:00"
			input["to"] = "2026-01-02T00:00:00Z"
			send(route, "{}", 400)
		}
		switch route {
		case "analytics":
			input["operation"] = "trends"
		case "recommendation":
			input["policy_uid"] = uuid.NewString()
			input["horizon_days"] = 30
			input["currency"] = "USD"
		}
		body, _ := json.Marshal(input)
		for k, v := range input {
			if k == "horizon_days" {
				input[k] = 0
			} else {
				input[k] = ""
			}
			if k == "resource_uid" {
				input[k] = "invalid"
			}
			invalid, _ := json.Marshal(input)
			send(route, string(invalid), 400)
			input[k] = v
		}
		send(route, string(body), 202)
	}
	var saved []jobs.Job
	if err := db.Find(&saved).Error; err != nil || len(saved) != 3 {
		t.Fatal(saved, err)
	}
	for _, j := range saved {
		if j.OrganizationID == nil || *j.OrganizationID != id.org || !strings.Contains(string(j.Payload), uid) {
			t.Fatal(j)
		}
	}
	if err = db.Migrator().DropTable(&jobs.Job{}); err != nil {
		t.Fatal(err)
	}
	send("acquisition", "{}", 500)
}

type handlers struct {
	jobs.Worker
	byType map[string]jobs.HandlerFunc
}

func (h handlers) RegisterHandler(name string, fn jobs.HandlerFunc) { h.byType[name] = fn }

type trainer struct {
	ai.MLPort
	t *testing.T
}

func (m trainer) Train(_ context.Context, _ uuid.UUID, _, name, _, algorithm string, hours int32) (*pb.TrainResponse, error) {
	if algorithm != "random_forest" || hours != 720 {
		m.t.Fatal(algorithm, hours)
	}
	switch name {
	case "error":
		return nil, context.Canceled
	case "failed":
		return &pb.TrainResponse{Status: "failed"}, nil
	}
	return &pb.TrainResponse{Status: "ok"}, nil
}
func TestWorkerContracts(t *testing.T) {
	h := handlers{byType: map[string]jobs.HandlerFunc{}}
	registerWorkers(h, nil, nil, nil, nil, nil)
	ctx := t.Context()
	for name, fn := range h.byType {
		if err := fn(ctx, nil); err == nil || !strings.Contains(err.Error(), "not configured") {
			t.Fatal(name, err)
		}
	}
	db, err := database.Open(database.Config{Driver: database.DriverSQLite, DSN: ":memory:"})
	if err != nil {
		t.Fatal(err)
	}
	data := dr.NewDataRepository(db)
	svc := analytics.NewService(ar.NewAnalyticsRepository(db), data, data, data, nil, 1)
	registerWorkers(h, &acquisition.Service{}, &reporting.Service{}, svc, &recommendation.Service{}, trainer{t: t})
	uid := uuid.NewString()
	check := func(name, body string) {
		t.Helper()
		if err := h.byType[name](ctx, []byte(body)); err == nil {
			t.Fatalf("%s accepted %s", name, body)
		}
	}
	for name := range h.byType {
		if name != "acquisition:cost" {
			check(name, "{")
			if name != "acquisition:run" {
				check(name, "{}")
			}
		}
	}
	check("acquisition:run", `{"org_id":"invalid"}`)
	check("acquisition:run", `{"org_id":"`+uid+`","resource_uid":"invalid"}`)
	base := `{"resource_uid":"` + uid + `"`
	check("ml:train", base+`}`)
	check("ml:train", base+`,"model_name":"x"}`)
	for _, name := range []string{"error", "failed", "candidate"} {
		err := h.byType["ml:train"](ctx, []byte(base+`,"model_name":"`+name+`","model_version":"1"}`))
		if (err == nil) != (name == "candidate") {
			t.Fatal(name, err)
		}
	}
	check("recommendation:generate", base+`}`)
	base += `,"policy_uid":"` + uid + `"`
	for _, name := range []string{"analytics:compute", "recommendation:generate"} {
		check(name, base+`}`)
		check(name, base+`,"from":"2026-01-01T00:00:00Z"}`)
	}
	base += `,"from":"2026-01-01T00:00:00Z","to":"2026-01-02T00:00:00Z"`
	check("recommendation:generate", base+`}`)
	check("analytics:compute", base+`,"operation":"percentiles"}`)
	for _, op := range strings.Fields("unknown percentiles feature_snapshot trends patterns capacity costs forecast") {
		check("analytics:compute", base+`,"operation":"`+op+`","metric_code":"cpu_percent","horizon_steps":1}`)
	}
}
