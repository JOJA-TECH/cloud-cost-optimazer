package adapters

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"github.com/google/uuid"
)

func TestRetryAfterAndTemporaryFailure(t *testing.T) {
	var count atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch count.Add(1) {
		case 1:
			w.Header().Set("Retry-After", "0")
			w.WriteHeader(http.StatusTooManyRequests)
		case 2:
			w.WriteHeader(http.StatusServiceUnavailable)
		default:
			w.WriteHeader(http.StatusOK)
		}
	}))
	defer server.Close()
	key := uuid.NewString()
	req, err := http.NewRequest("GET", server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	resp, err := doWithRetry(t.Context(), server.Client(), req, 2, time.Microsecond, key)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 || count.Load() != 3 || RetryAttempts()[key] < 1 {
		t.Fatal("expected recovery after two transient failures")
	}
	cancelled, cancel := context.WithCancel(t.Context())
	cancel()
	if _, err := doWithRetry(cancelled, server.Client(), req, 2, time.Hour, key); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
}

func TestCircuitReopensAfterFailedProbe(t *testing.T) {
	cb := newCircuitBreaker(2, time.Hour)
	cb.recordFailure()
	if !cb.allow() {
		t.Fatal("opened before failure threshold")
	}
	cb.recordFailure()
	if cb.allow() {
		t.Fatal("open circuit admitted request")
	}
	cb.lastFail = time.Now().Add(-2 * time.Hour)
	if !cb.allow() {
		t.Fatal("no probe after cooldown")
	}
	cb.recordFailure()
	if cb.allow() {
		t.Fatal("failed probe must reopen circuit")
	}
	cb.lastFail = time.Now().Add(-2 * time.Hour)
	if !cb.allow() {
		t.Fatal("expected recovery probe")
	}
	cb.recordSuccess()
	if !cb.allow() || cb.failures != 0 {
		t.Fatal("successful probe must reset failures")
	}
}
