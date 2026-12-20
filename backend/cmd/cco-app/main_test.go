package main

import (
	"encoding/json"
	"errors"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam"
	ir "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam/repositories"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/platform/database"
	"github.com/google/uuid"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestIdentityLifecycle(t *testing.T) {
	ctx := t.Context()
	check := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	db, err := database.Open(database.Config{Driver: database.DriverSQLite, DSN: ":memory:", MaxOpenConns: 1})
	check(err)
	check(database.Migrate(db))
	check(iam.SeedSystemRoles(db))
	check(iam.SeedReportPermissions(db))
	repo := compositeRepo{iam.NewUserRepository(db), ir.NewRoleRepository(db), ir.NewPermissionRepository(db), ir.NewUserRoleRepository(db), ir.NewExternalIdentityRepository(db), ir.NewMembershipRepository(db), ir.NewProjectRepository(db)}
	user, err := repo.CreateUser(ctx, iam.CreateUserInput{DisplayName: "Test", Email: "user@example.org"})
	check(err)
	name, active, verified := "Updated", "active", true
	updated, err := repo.UpdateUser(ctx, user.ID, iam.UpdateUserInput{DisplayName: &name, EmailVerified: &verified, Status: &active})
	check(err)
	if updated.DisplayName != name || !updated.EmailVerified {
		t.Fatal(updated)
	}
	role, err := repo.FindRoleByCode(ctx, "platform_admin")
	check(err)
	roles, err := repo.ListRoles(ctx)
	check(err)
	if len(roles) == 0 {
		t.Fatal("roles not seeded")
	}
	check(repo.AssignRole(ctx, user.ID, role.RoleID, nil))
	assigned, err := repo.ListUserRolesByRole(ctx, role.RoleID)
	check(err)
	if len(assigned) != 1 || assigned[0].UserID != user.ID {
		t.Fatal(assigned)
	}
	perms, err := repo.ListPermissionsByRole(ctx, role.RoleID)
	check(err)
	all, err := repo.ListPermissions(ctx)
	check(err)
	if len(perms) == 0 || len(perms) > len(all) {
		t.Fatal(perms)
	}
	p, err := repo.FindPermissionByID(ctx, perms[0].PermissionID)
	check(err)
	byCode, err := repo.FindPermissionByCode(ctx, p.PermissionCode)
	check(err)
	if p.PermissionID != byCode.PermissionID {
		t.Fatal(p, byCode)
	}
	org, project := uuid.New(), uuid.New()
	check(db.Table("organizations").Create(&database.OrganizationModel{OrganizationID: org, CreatedAt: time.Now()}).Error)
	check(db.Table("projects").Create(&database.ProjectModel{ProjectID: project, OrganizationID: org, CreatedBy: &user.ID, CreatedAt: time.Now()}).Error)
	_, err = repo.AddMember(ctx, iam.AddMemberInput{OrgID: org, UserID: user.ID, MembershipRole: "owner"})
	check(err)
	if err := repo.RemoveMember(ctx, org, user.ID); !errors.Is(err, iam.ErrLastOwner) {
		t.Fatal(err)
	}
	members, err := repo.ListMembershipsByOrg(ctx, org)
	check(err)
	users, err := repo.ListUsers(ctx, iam.UserListFilter{OrgID: &org, Limit: 5})
	check(err)
	if len(members) != 1 || len(users) != 1 || users[0].ID != user.ID {
		t.Fatal(members, users)
	}
	projects, err := repo.ListProjectsByOrg(ctx, org)
	check(err)
	_, err = repo.FindProjectByID(ctx, project)
	check(err)
	allowed, err := repo.CheckUserProjectAccess(ctx, user.ID, project)
	check(err)
	if !allowed || len(projects) != 1 {
		t.Fatal("missing project access")
	}
	viewer := "viewer"
	mem, err := repo.UpdateMember(ctx, org, user.ID, iam.UpdateMemberInput{MembershipRole: &viewer, Status: &active})
	check(err)
	if mem.MembershipRole != viewer {
		t.Fatal(mem)
	}
	linked, err := repo.LinkExternalIdentity(ctx, iam.CreateExternalIdentityInput{UserID: user.ID, Provider: "entra_id", Subject: "sample"})
	check(err)
	check(repo.UpdateExternalIdentityLastSeen(ctx, linked.ExternalIdentityID))
	_, err = repo.FindExternalIdentityByProviderSubject(ctx, "entra_id", "sample")
	check(err)
	ids, err := repo.FindExternalIdentitiesByUser(ctx, user.ID)
	check(err)
	if len(ids) != 1 || ids[0].ExternalIdentityID != linked.ExternalIdentityID {
		t.Fatal(ids)
	}
	check(repo.RevokeRole(ctx, user.ID, role.RoleID))
	check(repo.RemoveMember(ctx, org, user.ID))
	check(repo.DeleteUser(ctx, user.ID))
	if _, err = repo.FindUserByID(ctx, user.ID); err == nil {
		t.Fatal("user still present")
	}
}

func TestLocalServer(t *testing.T) {
	defer slog.SetDefault(slog.Default())
	for _, key := range strings.Fields("CCO_ENV CCO_DB_DRIVER CCO_DATA_DSN CCO_VALKEY_ADDR CCO_OIDC_ISSUER_URL CCO_OIDC_CLIENT_ID CCO_CSRF_STRICT CCO_JWT_SIGNING_KEY CCO_CLOUD_PROVIDER_MODE CCO_M2M_CLIENTS") {
		t.Setenv(key, "")
	}
	t.Setenv("CCO_DB_DSN", "file:auth?mode=memory&cache=shared")
	t.Setenv("CCO_ALLOWED_ORIGINS", "http://localhost:3000")
	runServer(func(server *http.Server) error {
		request := func(method, path, body, token string, status int) map[string]any {
			t.Helper()
			w := httptest.NewRecorder()
			r := httptest.NewRequest(method, path, strings.NewReader(body))
			r.Header.Set("Content-Type", "application/json")
			if token != "" {
				r.Header.Set("Authorization", "Bearer "+token)
			}
			server.Handler.ServeHTTP(w, r)
			if w.Code != status {
				t.Errorf("%s: expected %d got %d: %.120s", path, status, w.Code, w.Body.String())
			}
			var result map[string]any
			json.Unmarshal(w.Body.Bytes(), &result)
			return result
		}
		for _, path := range []string{"/", "/healthz"} {
			request("GET", path, "", "", 200)
		}
		// The in-memory SQLite schema has no PostgreSQL migration ledger.
		if request("GET", "/readyz", "", "", 503)["code"] != "NOT_READY" {
			t.Error("missing readiness diagnostic")
		}
		for _, path := range []string{"/auth/register", "/auth/login", "/auth/m2m/token", "/auth/token/refresh"} {
			request("POST", path, "{", "", 400)
			status := 400
			if path == "/auth/login" {
				status = 401
			}
			request("POST", path, "{}", "", status)
		}
		request("GET", "/api/v1/users", "", "", 401)
		request("GET", "/api/v1/users", "", "invalid", 401)
		const user = `{"email":"test@example.org","display_name":"QA","password":"Testing42!local"}`
		request("POST", "/auth/register", user, "", 201)
		request("POST", "/auth/register", user, "", 409)
		request("POST", "/auth/login", strings.Replace(user, "Testing42!local", "incorrect", 1), "", 401)
		login := request("POST", "/auth/login", user, "", 200)
		token, _ := login["access_token"].(string)
		refresh, _ := login["refresh_token"].(string)
		if token == "" || refresh == "" {
			t.Fatal("expected both tokens")
		}
		request("GET", "/api/v1/users", "", token, 403)
		request("POST", "/auth/token/refresh", `{"refresh_token":"`+refresh+`"}`, "", 200)
		request("POST", "/auth/token/refresh", `{"refresh_token":"bad"}`, "", 401)
		return nil
	})
}

func TestServerSettings(t *testing.T) {
	clients, scopes := parseM2MClients(" |bad|app:hash:a,b, |test:value|:x")
	if len(clients) != 2 || clients["app"] != "hash" || strings.Join(scopes["app"], ",") != "a,b" {
		t.Fatal(clients, scopes)
	}
	for _, v := range []string{"-1", "bad", "0", ""} {
		t.Setenv("CCO_TEST", v)
		if envDays("CCO_TEST", 1) != 1 || envInt("CCO_TEST", 1) != 1 || envSeconds("CCO_TEST", 1) != 1 {
			t.Fatal(v)
		}
	}
	t.Setenv("CCO_TEST", "2")
	if envDays("CCO_TEST", 1) != 48*time.Hour || envInt("CCO_TEST", 1) != 2 || envSeconds("CCO_TEST", 1) != 2*time.Second {
		t.Fatal("positive config")
	}
	now := time.Unix(0, 0)
	raw := `{"v":1}`
	if ptrTime(nil) != "" || ptrTime(&now) != "1970-01-01T00:00:00Z" || ptrStr(nil) != "" || ptrStr(&raw) != raw || string(modelJSON(nil)) != "{}" || string(modelJSON(&raw)) != raw {
		t.Fatal("model serialization")
	}
	for _, h := range []http.HandlerFunc{listUsers(nil), canHandler(iam.NewPermissionEngine(nil))} {
		r := httptest.NewRequest("GET", "/", nil)
		w := httptest.NewRecorder()
		h(w, r)
		if w.Code != 401 {
			t.Fatal(w.Code)
		}
		w = httptest.NewRecorder()
		h(w, r.WithContext(iam.WithIdentityContext(r.Context(), iam.IdentityContext{SystemRoles: []string{"platform_admin"}})))
		if w.Code != 200 || !json.Valid(w.Body.Bytes()) {
			t.Fatal(w.Body)
		}
	}
}
