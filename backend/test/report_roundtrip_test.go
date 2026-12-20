package test

import (
	"bytes"
	"context"
	"errors"
	aa "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/audit/adapters"
	r "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/reporting"
	a "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/reporting/adapters"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/reporting/repositories"
	"github.com/google/uuid"
	"log/slog"
	"strings"
	"testing"
	"time"
)

func TestReportRoundTrip(t *testing.T) {
	ctx := t.Context()
	check := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	db := openTestDB(t)
	user, org, project, resource := uuid.New(), uuid.New(), uuid.New(), uuid.New()
	seedOrgAndProject(t, db, org, user, project)
	repo := repositories.NewReportRepository(db)
	job, err := repo.CreateJob(ctx, r.ReportGenerationJob{ProjectID: project, RequestedBy: user, ReportType: "optimization", Parameters: map[string]any{"format": "html"}})
	check(err)
	pending, err := repo.ListPendingJobs(ctx)
	check(err)
	if len(pending) != 1 || pending[0].UID != job.UID {
		t.Fatal(pending)
	}
	var log bytes.Buffer
	sink := a.NewAuditSink(aa.NewSlogAuditLogger(slog.New(slog.NewJSONHandler(&log, nil))))
	check(sink.RecordReportGenerationStarted(ctx, job, r.OptimizationReportInput{}))
	now := time.Now().UTC()
	value, code := 23.0, "cpu"
	report := r.Report{UID: job.UID, ResourceUID: &resource, ProjectID: project, Title: "Costs <QA>", Description: "demo", Format: r.ReportFormatHTML, CreatedAt: now, CompletedAt: &now,
		DataQuality:      r.ReportDataQuality{Status: "degraded", Missing: []string{"latency"}},
		SourceReferences: []r.ReportSourceReference{{Reference: "telemetry"}},
		Sections: []r.ReportSection{
			{Order: 2, Title: "Summary", Description: "Details", Data: map[string]any{"key": "<test>", "null": nil, "amount": 2.0, "active": true, "nested": []int{1, 2}}},
			{Order: 1, Title: "Analysis", Metrics: []r.ReportMetric{{Label: "Usage", Value: value, Quality: &value}},
				Recommendations: []r.ReportRecommendation{{Action: "resize", Risk: &r.RiskView{Level: "low"}, Rationale: "low CPU", TraceAvailable: true, EstimatedSaving: r.EstimatedSavingView{Currency: "USD"}}},
				Evidence:        []r.ReportEvidence{{MetricCode: &code, Value: &value, WindowStart: &now}, {}}},
		}}
	formatter := a.NewHTMLFormatter()
	formatted, err := formatter.Format(ctx, report)
	check(err)
	html := string(formatted.Body)
	if strings.Contains(html, "<QA>") || !strings.Contains(html, "&lt;QA&gt;") || !strings.Contains(html, "low CPU") || strings.Index(html, "Analysis") > strings.Index(html, "Summary") {
		t.Fatal("unsafe or unordered report")
	}
	if _, err := formatter.Format(ctx, r.Report{}); !errors.Is(err, r.ErrReportFormatUnsupported) {
		t.Fatal(err)
	}
	cancelled, cancel := context.WithCancel(ctx)
	cancel()
	if _, err := formatter.Format(cancelled, report); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
	storage, err := a.NewLocalFilesystemObjectStorage(t.TempDir())
	check(err)
	exporter := a.NewObjectStorageExportAdapter(storage)
	artifact, err := exporter.Export(ctx, formatted)
	check(err)
	saved, err := repo.SaveArtifact(ctx, job.UID, artifact)
	check(err)
	check(sink.RecordReportExported(ctx, job, report, saved))
	job.Status = r.ReportJobStatusCompleted
	job.CompletedAt = &now
	check(repo.UpdateJob(ctx, job))
	check(sink.RecordReportGenerationCompleted(ctx, job, report))
	reloaded, err := repo.GetJob(ctx, job.UID)
	check(err)
	if reloaded.Status != job.Status || reloaded.Parameters["format"] != "html" {
		t.Fatal(reloaded)
	}
	stored, err := repo.GetArtifact(ctx, saved.UID)
	check(err)
	body, err := exporter.Download(ctx, stored)
	check(err)
	if !bytes.Equal(body, formatted.Body) {
		t.Fatal("download changed")
	}
	check(sink.RecordReportDownloaded(ctx, job, stored))
	check(storage.Delete(ctx, stored.StorageURI))
	_, err = exporter.Download(ctx, stored)
	if err == nil {
		t.Fatal("deleted report still available")
	}
	check(sink.RecordReportGenerationFailed(ctx, job, job.UID, err))
	if strings.Count(log.String(), "\n") != 5 {
		t.Fatal(log.String())
	}
	if _, err = repo.GetJob(ctx, uuid.New()); !errors.Is(err, r.ErrReportNotFound) {
		t.Fatal(err)
	}
	if _, err = repo.GetArtifact(ctx, uuid.New()); err == nil {
		t.Fatal("expected missing artifact")
	}
	if _, err = repo.SaveArtifact(ctx, uuid.Nil, stored); err == nil {
		t.Fatal("missing job id accepted")
	}
}
