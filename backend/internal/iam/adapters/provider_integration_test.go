package adapters

import (
	"context"
	"crypto/rand"
	"crypto/rsa"
	"encoding/json"
	"errors"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam"
	ir "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/iam/repositories"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/platform/database"
	"github.com/golang-jwt/jwt/v5"
	"github.com/google/uuid"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

type providerStore struct {
	iam.UserRepository
	iam.RoleRepository
	iam.UserRoleRepository
	iam.PermissionRepository
	iam.ExternalIdentityRepository
	iam.MembershipRepository
	iam.ProjectRepository
}

func TestLocalProviders(t *testing.T) {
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
	store := providerStore{iam.NewUserRepository(db), ir.NewRoleRepository(db), ir.NewUserRoleRepository(db), ir.NewPermissionRepository(db), ir.NewExternalIdentityRepository(db), ir.NewMembershipRepository(db), ir.NewProjectRepository(db)}
	mgr := iam.NewTokenManager(iam.DefaultTokenConfig(uuid.NewString()), db)
	secret := uuid.NewString()
	hash, err := iam.HashPassword(secret)
	check(err)
	sp := NewServicePrincipalAdapter(SPConfig{TokenManager: mgr, Repo: store, Clients: map[string]string{"worker": hash}, AllowedScopes: map[string][]string{"worker": {"read"}}})
	cred := iam.Credentials{Type: "client_credentials", ClientID: "worker", ClientSecret: secret, Scope: "read"}
	service, err := sp.Authenticate(ctx, cred)
	check(err)
	if service.AuthMethod != "service_principal" || service.UserID == uuid.Nil {
		t.Fatal(service)
	}
	cred.Scope = "write"
	if _, err = sp.Authenticate(ctx, cred); !errors.Is(err, iam.ErrInsufficientScope) {
		t.Fatal(err)
	}
	payload, _ := json.Marshal(iam.M2MTokenRequest{ClientID: "worker", ClientSecret: secret, Scope: "read"})
	w := httptest.NewRecorder()
	iam.NewM2MTokenHandler(sp, mgr).ServeHTTP(w, httptest.NewRequest("POST", "/", strings.NewReader(string(payload))))
	if w.Code != 200 || !strings.Contains(w.Body.String(), service.UserID.String()) {
		t.Fatal("service identity was not reused")
	}

	key, err := rsa.GenerateKey(rand.Reader, 2048)
	check(err)
	keys := jwksTestServer(t, map[string]*rsa.PublicKey{"fixture": &key.PublicKey})
	sign := func(issuer string) string {
		token := jwt.NewWithClaims(jwt.SigningMethodRS256, jwt.MapClaims{"iss": issuer, "aud": "app", "appid": "app", "oid": "object-id", "sub": "subject", "preferred_username": "tester@example.org", "exp": time.Now().Add(time.Hour).Unix()})
		token.Header["kid"] = "fixture"
		raw, err := token.SignedString(key)
		if err != nil {
			panic(err)
		}
		return raw
	}
	mi := NewManagedIdentityAdapter(MIConfig{Repo: store, TokenManager: mgr, TenantID: "tenant", AllowedClientIDs: map[string][]string{"app": {"viewer"}}})
	mi.jwks = newJWKSCache(keys.URL)
	managed := iam.Credentials{Type: "managed_identity", MIToken: sign("https://sts.windows.net/tenant/"), MIClientID: "app"}
	first, err := mi.Authenticate(ctx, managed)
	check(err)
	again, err := mi.Authenticate(ctx, managed)
	check(err)
	if first.UserID != again.UserID || first.AuthMethod != "managed_identity" {
		t.Fatal(first, again)
	}
	managed.MIClientID = "other"
	if _, err := mi.Authenticate(ctx, managed); !errors.Is(err, iam.ErrMIValidationFailed) {
		t.Fatal(err)
	}

	t.Setenv("CCO_DEFAULT_ORG_ID", "")
	discovery := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		base := "http://" + r.Host
		w.Header().Set("Content-Type", "application/json")
		if r.URL.Path == "/token" {
			json.NewEncoder(w).Encode(map[string]string{"access_token": "fixture", "token_type": "Bearer", "id_token": sign(base)})
			return
		}
		json.NewEncoder(w).Encode(map[string]string{"issuer": base, "authorization_endpoint": base + "/authorize", "token_endpoint": base + "/token", "jwks_uri": keys.URL})
	}))
	defer discovery.Close()
	oidc, err := NewOIDCAdapter(ctx, OIDCConfig{IssuerURL: discovery.URL, ClientID: "app", Repo: store, TokenManager: mgr, RedirectURL: "https://example.org/callback", CookieSecure: true})
	check(err)
	for _, cfg := range []OIDCConfig{{}, {TokenManager: mgr}, {TokenManager: mgr, Repo: store, IssuerURL: "://"}} {
		if _, err := NewOIDCAdapter(ctx, cfg); err == nil {
			t.Fatal("accepted incomplete provider configuration")
		}
	}
	for _, input := range []iam.Credentials{{}, {Type: "oidc"}, {Type: "oidc", IDToken: "invalid"}} {
		if _, err := oidc.Authenticate(ctx, input); err == nil {
			t.Fatal("accepted invalid OIDC credentials")
		}
	}
	for _, h := range []http.Handler{iam.NewOIDCSessionHandler(mgr), iam.NewOIDCCallbackHandler(oidc, mgr, "", true, "/")} {
		r := httptest.NewRequest("GET", "/?state=wrong&code=test", nil)
		r.AddCookie(&http.Cookie{Name: "cco_access", Value: "expired"})
		r.AddCookie(&http.Cookie{Name: "cco_oidc_state", Value: "expected"})
		response := httptest.NewRecorder()
		h.ServeHTTP(response, r)
		if response.Code != 400 && response.Code != 401 {
			t.Fatal(response.Code)
		}
	}
	w = httptest.NewRecorder()
	iam.NewOIDCLoginHandler(oidc, "", true).ServeHTTP(w, httptest.NewRequest("GET", "/", nil))
	state := w.Result().Cookies()[0]
	if !state.HttpOnly || !state.Secure || !strings.Contains(w.Header().Get("Location"), state.Value) {
		t.Fatal("invalid state cookie")
	}
	cb := iam.NewOIDCCallbackHandler(oidc, mgr, "", true, "https://example.org/")
	var identity iam.IdentityContext
	cb.SetLoginHook(func(_ context.Context, ic iam.IdentityContext) { identity = ic })
	req := httptest.NewRequest("GET", "/?code=test&state="+state.Value, nil)
	req.AddCookie(state)
	w = httptest.NewRecorder()
	cb.ServeHTTP(w, req)
	if w.Code != 302 || identity.Email != "tester@example.org" {
		t.Fatal(w.Code, w.Body)
	}
	session := httptest.NewRequest("GET", "/", nil)
	for _, c := range w.Result().Cookies() {
		session.AddCookie(c)
	}
	w = httptest.NewRecorder()
	iam.NewOIDCSessionHandler(mgr).ServeHTTP(w, session)
	if w.Code != 200 || !strings.Contains(w.Body.String(), identity.Email) {
		t.Fatal("session did not retain user")
	}
	second, err := oidc.ExchangeCode(ctx, "again")
	check(err)
	if second.UserID != identity.UserID {
		t.Fatal("duplicate OIDC user")
	}
	w = httptest.NewRecorder()
	oidc.SetAuthCookies(w, "a", "b", time.Minute, time.Hour)
	oidc.ClearAuthCookies(w)
	if len(w.Result().Cookies()) != 4 {
		t.Fatal("expected creation and removal of both cookies")
	}
}
