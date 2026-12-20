package adapters

import (
	"context"
	"encoding/csv"
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/reporting"
	"github.com/google/uuid"
)

func TestObjectStorageExportAdapterUsesInMemoryStorage(t *testing.T) {
	storage := NewInMemoryObjectStorage()
	exporter := NewObjectStorageExportAdapter(storage)
	formatted := formattedReportForTest()

	artifact, err := exporter.Export(context.Background(), formatted)
	if err != nil {
		t.Fatalf("Export() error = %v", err)
	}
	body, err := storage.Get(context.Background(), artifact.StorageURI)
	if err != nil || string(body) != string(formatted.Body) {
		t.Fatalf("stored artifact read error=%v body=%q", err, body)
	}
	if artifact.FileSizeBytes == nil || *artifact.FileSizeBytes != int64(len(formatted.Body)) {
		t.Fatalf("artifact size metadata = %#v", artifact.FileSizeBytes)
	}
	if artifact.ChecksumSHA256 == nil || *artifact.ChecksumSHA256 == "" {
		t.Fatalf("artifact checksum metadata = %#v", artifact.ChecksumSHA256)
	}
}

func TestObjectStorageExportAdapterWritesLocalFile(t *testing.T) {
	storage, err := NewLocalFilesystemObjectStorage(t.TempDir())
	if err != nil {
		t.Fatalf("NewLocalFilesystemObjectStorage() error = %v", err)
	}
	formatted := formattedReportForTest()
	artifact, err := NewObjectStorageExportAdapter(storage).Export(context.Background(), formatted)
	if err != nil {
		t.Fatalf("Export() error = %v", err)
	}
	uri, err := url.Parse(artifact.StorageURI)
	if err != nil {
		t.Fatalf("parse artifact URI: %v", err)
	}
	if uri.Scheme != "file" {
		t.Fatalf("artifact URI scheme = %q, want file", uri.Scheme)
	}
	body, err := os.ReadFile(filepath.FromSlash(uri.Path))
	if err != nil {
		t.Fatalf("read exported artifact: %v", err)
	}
	if string(body) != string(formatted.Body) {
		t.Fatalf("exported body = %q", body)
	}
}

func TestObjectStorageExportAdapterRejectsInvalidMetadata(t *testing.T) {
	formatted := formattedReportForTest()
	formatted.SizeBytes++
	_, err := NewObjectStorageExportAdapter(NewInMemoryObjectStorage()).Export(context.Background(), formatted)
	if err == nil || !strings.Contains(err.Error(), "size does not match body") {
		t.Fatalf("Export() error = %v, want invalid size error", err)
	}
}

func TestCSVFormatterEscapesSpreadsheetFormulas(t *testing.T) {
	report := reporting.Report{
		Format: reporting.ReportFormatCSV, Title: "Reporte",
		Sections: []reporting.ReportSection{{
			Key: "recommendations", Title: "Recomendaciones",
			Recommendations: []reporting.ReportRecommendation{{
				RecommendationUID: uuid.New(),
				Action:            "=1+1",
				Status:            "pending",
			}},
		}},
	}
	formatted, err := NewCSVFormatter().Format(context.Background(), report)
	if err != nil {
		t.Fatalf("Format() error = %v", err)
	}
	rows, err := csv.NewReader(strings.NewReader(string(formatted.Body))).ReadAll()
	if err != nil {
		t.Fatalf("parse formatted CSV: %v", err)
	}
	if len(rows) != 2 {
		t.Fatalf("expected header + 1 row, got %d rows", len(rows))
	}
	// action está en la columna índice 2.
	if rows[1][2] != "'=1+1" {
		t.Fatalf("action cell = %q, want formula-safe %q", rows[1][2], "'=1+1")
	}
}

func formattedReportForTest() reporting.FormattedReport {
	body := []byte(`{"report":"test"}`)
	return reporting.FormattedReport{
		Format: reporting.ReportFormatJSON, ContentType: "application/json",
		Filename: "report.json", Body: body, SizeBytes: int64(len(body)),
	}
}

func TestStorageCancellationAndInvalidArtifacts(t *testing.T) {
	ctx := t.Context()
	stopped, cancel := context.WithCancel(ctx)
	cancel()
	disk, err := NewLocalFilesystemObjectStorage(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	check := func(err, want error) {
		t.Helper()
		if !errors.Is(err, want) {
			t.Fatal(err, want)
		}
	}
	for _, store := range []reporting.ReportArtifactStorage{disk, &InMemoryObjectStorage{}} {
		_, err = store.Put(stopped, "file", []byte("data"))
		check(err, context.Canceled)
		_, err = store.Put(ctx, "file", nil)
		check(err, errInvalidFormattedReport)
		uri, err := store.Put(ctx, "file", []byte("data"))
		check(err, nil)
		_, err = store.Get(stopped, uri)
		check(err, context.Canceled)
		check(store.Delete(stopped, uri), context.Canceled)
		check(store.Delete(ctx, uri), nil)
		check(store.Delete(ctx, uri), reporting.ErrReportNotFound)
		exporter := NewObjectStorageExportAdapter(store)
		input := formattedReportForTest()
		_, err = exporter.Export(stopped, input)
		check(err, context.Canceled)
		input.Filename = ".."
		_, err = exporter.Export(ctx, input)
		check(err, errInvalidFormattedReport)
		_, err = exporter.Download(stopped, reporting.ReportArtifact{})
		check(err, context.Canceled)
		_, err = exporter.Download(ctx, reporting.ReportArtifact{})
		check(err, reporting.ErrInvalidReportRequest)
		_, err = exporter.Download(ctx, reporting.ReportArtifact{StorageURI: uri})
		check(err, reporting.ErrReportNotFound)
	}
	if _, err = disk.Get(ctx, "%zz"); err == nil {
		t.Fatal("invalid URI accepted")
	}
	if err = disk.Delete(ctx, "%zz"); err == nil {
		t.Fatal("invalid URI accepted")
	}
	if _, err = NewLocalFilesystemExportAdapter(""); err == nil {
		t.Fatal("missing root accepted")
	}
}

func TestReportRetentionAndQuota(t *testing.T) {
	t.Setenv("CCO_REPORTS_MAX_FILES", "1")
	t.Setenv("CCO_REPORTS_TTL_HOURS", "2")
	t.Setenv("CCO_REPORTS_MAX_SIZE_MB", "1")
	ctx := t.Context()
	store, err := NewLocalFilesystemObjectStorage(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	uri, err := store.Put(ctx, "one.json", []byte("{}"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err = store.Put(ctx, "two.json", []byte("{}")); err == nil {
		t.Fatal("file quota not enforced")
	}
	location, err := url.Parse(uri)
	if err != nil {
		t.Fatal(err)
	}
	past := time.Now().Add(-3 * time.Hour)
	if err = os.Chtimes(location.Path, past, past); err != nil {
		t.Fatal(err)
	}
	if _, err = store.Put(ctx, "big.json", make([]byte, 1024*1024)); err != nil {
		t.Fatal(err)
	}
	if _, err = store.Get(ctx, uri); !errors.Is(err, reporting.ErrReportNotFound) {
		t.Fatal("expired file was retained")
	}
	t.Setenv("CCO_REPORTS_MAX_FILES", "2")
	if _, err = store.Put(ctx, "more.json", []byte("{}")); err == nil || !strings.Contains(err.Error(), "MB") {
		t.Fatal("size quota not enforced", err)
	}
	cancelled, cancel := context.WithCancel(ctx)
	cancel()
	if err = store.Delete(cancelled, uri); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
}

func TestExportAdaptersRoundTrip(t *testing.T) {
	local, err := NewLocalFilesystemExportAdapter(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	memory := NewInMemoryExportAdapter()
	type exporter interface {
		Export(context.Context, reporting.FormattedReport) (reporting.ReportArtifact, error)
		Download(context.Context, reporting.ReportArtifact) ([]byte, error)
	}
	for _, dst := range []exporter{memory, local} {
		input := formattedReportForTest()
		artifact, err := dst.Export(t.Context(), input)
		if err != nil {
			t.Fatal(err)
		}
		body, err := dst.Download(t.Context(), artifact)
		if err != nil || string(body) != string(input.Body) {
			t.Fatal(string(body), err)
		}
		if dst == memory {
			copy, err := memory.Read(t.Context(), artifact.StorageURI)
			if err != nil || string(copy) != string(body) {
				t.Fatal(err)
			}
		}
		input.Checksum = "different"
		if _, err := dst.Export(t.Context(), input); err == nil {
			t.Fatal("checksum mismatch accepted")
		}
	}
}

func TestInMemoryObjectStoragePutGetDelete(t *testing.T) {
	storage := NewInMemoryObjectStorage()
	uri, err := storage.Put(context.Background(), "test.txt", []byte("hello"))
	if err != nil {
		t.Fatalf("Put() error = %v", err)
	}
	if uri == "" {
		t.Fatal("Put() returned empty URI")
	}
	body, err := storage.Get(context.Background(), uri)
	if err != nil || string(body) != "hello" {
		t.Fatalf("Get() error=%v body=%q", err, body)
	}
	if err := storage.Delete(context.Background(), uri); err != nil {
		t.Fatalf("Delete() error = %v", err)
	}
	if _, err := storage.Get(context.Background(), uri); !errors.Is(err, reporting.ErrReportNotFound) {
		t.Fatalf("Get() after delete error=%v, want ErrReportNotFound", err)
	}
}

func TestLocalFilesystemObjectStoragePutGetDelete(t *testing.T) {
	storage, err := NewLocalFilesystemObjectStorage(t.TempDir())
	if err != nil {
		t.Fatalf("NewLocalFilesystemObjectStorage() error = %v", err)
	}
	uri, err := storage.Put(context.Background(), "test.txt", []byte("world"))
	if err != nil {
		t.Fatalf("Put() error = %v", err)
	}
	if uri == "" {
		t.Fatal("Put() returned empty URI")
	}
	body, err := storage.Get(context.Background(), uri)
	if err != nil || string(body) != "world" {
		t.Fatalf("Get() error=%v body=%q", err, body)
	}
	if err := storage.Delete(context.Background(), uri); err != nil {
		t.Fatalf("Delete() error = %v", err)
	}
	if _, err := storage.Get(context.Background(), uri); !errors.Is(err, reporting.ErrReportNotFound) {
		t.Fatalf("Get() after delete error=%v, want ErrReportNotFound", err)
	}
}
