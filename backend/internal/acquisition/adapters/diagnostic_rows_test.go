package adapters

import (
	"github.com/DATA-DOG/go-sqlmock"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/acquisition"
	"net/url"
	"strings"
	"testing"
	"time"
)

func TestDiagnosticRowMapping(t *testing.T) {
	cfg := acquisition.SQLConfig{Server: "localhost", Database: "test db", User: "local", Password: "special @:/ chars"}
	dsn, err := url.Parse(dsnFor(cfg))
	if err != nil {
		t.Fatal(err)
	}
	if password, ok := dsn.User.Password(); !ok || password != cfg.Password || dsn.Query().Get("database") != cfg.Database || dsn.Query().Get("encrypt") != "true" {
		t.Error("DSN roundtrip failed")
	}
	db, mock, err := sqlmock.New(sqlmock.QueryMatcherOption(sqlmock.QueryMatcherEqual))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	ctx := t.Context()
	start := time.Date(2026, 1, 2, 3, 4, 0, 0, time.FixedZone("local", -5*3600))
	end := start.Add(time.Hour)
	mock.ExpectQuery(resourceStatsQuery).WithArgs(start.UTC()).WillReturnRows(sqlmock.NewRows(strings.Fields("end cpu io log memory instance dtu limit")).AddRow(end, 0, nil, 3, 4, 5, 6, 7))
	stats, err := queryResourceStats(ctx, db, start)
	if err != nil || len(stats) != 1 || stats[0].AvgDataIOPercent != nil || *stats[0].AvgCPUPercent != 0 || stats[0].EndTimeUTC != end.UTC() {
		t.Fatal(stats, err)
	}
	mock.ExpectQuery(sessionsQuery).WillReturnRows(sqlmock.NewRows([]string{"sessions"}).AddRow(14))
	samples, err := querySessions(ctx, db)
	if err != nil || len(samples) != 1 || *samples[0].Average != 14 || samples[0].IntervalSeconds != 60 {
		t.Fatal(samples, err)
	}
	rows := sqlmock.NewRows(strings.Fields("id text_id hash sql internal first last count duration cpu reads writes"))
	rows.AddRow(1, 2, []byte{1, 255}, "select 1", false, start, end, 8, 1000, 300, 5, 3)
	rows.AddRow(1, 2, nil, nil, nil, end, end, 2, 500, 100, 1, 2)
	rows.AddRow(2, nil, nil, nil, nil, start, end, nil, nil, nil, nil, nil)
	mock.ExpectQuery(queryStoreQuery).WillReturnRows(rows)
	queries, intervals, err := queryRuntimeStats(ctx, db)
	if err != nil || len(queries) != 2 || len(intervals) != 3 {
		t.Fatal(queries, intervals, err)
	}
	if *queries[0].QueryHash != "01ff" || queries[1].QuerySQLText != nil || *intervals[0].AvgDurationUS != 1000 || intervals[1].SnapshotAtUTC != intervals[2].SnapshotAtUTC {
		t.Fatal("incorrect Query Store conversion")
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}
