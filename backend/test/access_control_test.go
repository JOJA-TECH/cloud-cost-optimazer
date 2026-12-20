package test

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam/middleware"
	"github.com/google/uuid"
)

func TestDatabaseReadiness(t *testing.T) {
	app, data := openTestDB(t), openAcqDataDB(t)
	check := func(h iam.ReadyzHandler, want int) {
		t.Helper()
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest("GET", "/readyz", nil))
		if w.Code != want {
			t.Fatal(w.Code, w.Body.String())
		}
	}
	check(iam.ReadyzHandler{}, 503)
	h := iam.ReadyzHandler{DB: app, DataDB: data}
	check(h, 200)
	h.MigrateOK = func() bool { return false }
	check(h, 503)
	h.MigrateOK = nil
	conn, err := data.DB()
	if err != nil {
		t.Fatal(err)
	}
	if err := conn.Close(); err != nil {
		t.Fatal(err)
	}
	check(h, 503)
}

func TestScopedAccess(t *testing.T) {
	org, project := uuid.New(), uuid.New()
	auth := adminAuth(uuid.New(), uuid.New())
	endpoint := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ic, ok := iam.IdentityContextFromContext(r.Context())
		if !ok || ic.OrgID != org || ic.ProjectID == nil || *ic.ProjectID != project || ic.ProjectRole == nil || *ic.ProjectRole != "owner" {
			t.Fatal(ic)
		}
		w.WriteHeader(204)
	})
	req := httptest.NewRequest("POST", "/api/v1/private", nil)
	req.Header.Set("X-Org-ID", org.String())
	req.Header.Set("X-Project-ID", project.String())
	req.AddCookie(&http.Cookie{Name: "cco_access", Value: "fixture"})
	check := func(h http.Handler, expected int) {
		t.Helper()
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		if w.Code != expected {
			t.Fatal(w.Code, w.Body.String())
		}
	}
	for _, guard := range []func(http.Handler) http.Handler{middleware.RequireOrgRole("owner"), middleware.RequireRole("platform_admin"), middleware.RequirePermission(iam.NewPermissionEngine(nil), "analytics", "read")} {
		check(guard(endpoint), 401)
		check(auth.Handler(guard(endpoint)), 204)
	}
	check(auth.Handler(middleware.RequireRole("other")(endpoint)), 403)
	check(auth.Handler(middleware.RequireOrgRole("viewer")(endpoint)), 403)
	req.Header.Set("Authorization", "invalid")
	check(auth.Handler(endpoint), 401)
	req.Header.Del("Authorization")
	check(middleware.NewAuthMiddleware(fixtureToken{iam.IdentityContext{TokenExpiresAt: 1}}, fixtureRoles{}).Handler(endpoint), 401)
	req.AddCookie(&http.Cookie{Name: "cco_csrf", Value: "expected"})
	for _, token := range []string{"", "wrong", "expected"} {
		req.Header.Set("X-CSRF-Token", token)
		expected := 403
		if token == "expected" {
			expected = 204
		}
		check(middleware.CSRFMiddleware(true, auth.Handler(endpoint)), expected)
		check(middleware.CSRFMiddleware(false, auth.Handler(endpoint)), 204)
	}
}
