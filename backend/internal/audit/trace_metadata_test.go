package audit

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam"
	"github.com/google/uuid"
)

type eventCapture struct{ events []AuditEvent }

func (c *eventCapture) Record(_ context.Context, e AuditEvent) error {
	c.events = append(c.events, e)
	return nil
}

func TestTraceLifecycle(t *testing.T) {
	root := "/api/v1/cloud-accounts/" + uuid.NewString()
	for _, tc := range []struct {
		path    string
		status  int
		actions string
	}{
		{root + "/sync", 200, "resource_sync_started resource_sync_completed"},
		{root + "/validate", 400, "cloud_account_validation_failed"},
		{"/api/v1/cloud-accounts", 201, "cloud_account_registered"},
		{"/api/v1/acquisitions/run", 500, "acquisition_started acquisition_failed"},
		{"/auth/oidc/callback", 401, "user_login_failed"},
		{"/auth/login", 200, "user_login_succeeded"},
		{"/auth/register", 400, "user_registration_failed"},
		{"/auth/token/refresh", 400, "token_refresh_failed"},
		{root + "/sync", 403, "authorization_denied"},
		{root + "/sync", 401, ""}, {root + "/sync", 429, ""},
	} {
		recorder := &eventCapture{}
		h := TraceMiddleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if tc.status < 400 {
				iam.WithIdentityContext(r.Context(), iam.NewIdentityContext(uuid.New(), "", "", "test"))
			}
			w.WriteHeader(tc.status)
		}), recorder)
		method := "POST"
		if tc.path == "/auth/oidc/callback" {
			method = "GET"
		}
		req := httptest.NewRequest(method, tc.path, nil)
		req.Header.Set("User-Agent", "test")
		req.Header.Set("X-Correlation-ID", "invalid")
		req.Header.Set("X-Request-ID", "invalid")
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		var actions []string
		for _, event := range recorder.events {
			if event.Trace.CorrelationID.String() != w.Header().Get("X-Correlation-ID") || event.UserAgent == nil {
				t.Fatal(event)
			}
			actions = append(actions, event.Action)
		}
		if strings.Join(actions, " ") != tc.actions {
			t.Fatal(tc, actions)
		}
	}
}

func TestDecisionTraceMetadataValidation(t *testing.T) {
	id := uuid.New()
	for _, field := range strings.Fields("decision_trace_id resource_uid scenario_uid policy_uid policy_version risk_score confidence_score estimated_saving risk_level action status algorithm_version decision rationale evidence_count evidence_references input_references output_references") {
		meta := map[string]any{"decision_trace_id": uuid.NewString(), "resource_uid": uuid.NewString(), "decision": "resize"}
		meta[field] = false
		if _, err := decisionTraceFromEvent(AuditEvent{Metadata: meta}, id); err == nil || !strings.Contains(err.Error(), field) {
			t.Error(field, err)
		}
	}
	meta := map[string]any{"decision_trace_id": id.String(), "resource_uid": id.String()}
	event := AuditEvent{Metadata: meta}
	if _, err := decisionTraceFromEvent(event, id); err == nil {
		t.Fatal("missing decision")
	}
	meta["decision"] = "resize"
	meta["evidence_references"] = []string{"cpu"}
	for _, n := range []any{int(2), int64(2), float64(2), json.Number("2")} {
		meta["evidence_count"] = n
		for _, score := range []any{1, int64(1), float32(1), float64(1), json.Number("1")} {
			meta["risk_score"] = score
			trace, err := decisionTraceFromEvent(event, id)
			if err != nil || trace.EvidenceCount != 2 || *trace.RiskScore != 1 || trace.EvidenceReferences[0] != "cpu" {
				t.Fatal(trace, err)
			}
		}
	}
	for key, v := range map[string]any{"policy_version": json.Number("x"), "estimated_saving": json.Number("x"), "scenario_uid": "invalid", "evidence_references": []any{1}} {
		meta[key] = v
		if _, err := decisionTraceFromEvent(event, id); err == nil {
			t.Error(key)
		}
		delete(meta, key)
	}
}
