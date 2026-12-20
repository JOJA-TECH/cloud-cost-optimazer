package database

import (
	"errors"
	"github.com/DATA-DOG/go-sqlmock"
	"gorm.io/driver/postgres"
	"gorm.io/gorm"
	"strings"
	"testing"
)

// Validate the sequence and parameters sent to PostgreSQL, including the
// second startup. SQLite cannot execute PostgreSQL trigger or policy DDL.
func TestPostgresMigrationSequence(t *testing.T) {
	conn, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	db, err := gorm.Open(postgres.New(postgres.Config{Conn: conn}), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	exec := func(pattern string) { mock.ExpectExec(pattern).WillReturnResult(sqlmock.NewResult(0, 1)) }
	check := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
		if err := mock.ExpectationsWereMet(); err != nil {
			t.Fatal(err)
		}
	}
	const create = `CREATE TABLE IF NOT EXISTS app\.schema_migrations`
	const find = `SELECT checksum FROM app\.schema_migrations WHERE version = \$1`
	exec(create)
	for _, migration := range schemaMigrations {
		mock.ExpectQuery(find).WithArgs(migration.version).WillReturnRows(sqlmock.NewRows([]string{"checksum"}))
		exec(strings.Fields(migration.sql)[0] + " " + strings.Fields(migration.sql)[1])
		mock.ExpectExec(`INSERT INTO app\.schema_migrations`).WithArgs(migration.version, migration.checksum, sqlmock.AnyArg()).WillReturnResult(sqlmock.NewResult(0, 1))
	}
	check(runSchemaMigrations(db))
	exec(create)
	for _, migration := range schemaMigrations {
		mock.ExpectQuery(find).WithArgs(migration.version).WillReturnRows(sqlmock.NewRows([]string{"checksum"}).AddRow(migration.checksum))
	}
	check(runSchemaMigrations(db))
	exec(create)
	mock.ExpectQuery(find).WithArgs(schemaMigrations[0].version).WillReturnRows(sqlmock.NewRows([]string{"checksum"}).AddRow("different"))
	if err := runSchemaMigrations(db); err == nil || !strings.Contains(err.Error(), "schema drift") {
		t.Fatal(err)
	}
	for _, statement := range []string{"ALTER TABLE audit.events", "ALTER TABLE audit.events", "idx_audit_correlation_time", "idx_audit_operation_time", "idx_audit_recommendation", "FUNCTION audit.reject_event_mutation", "CREATE TRIGGER trg_audit_events_no_row_mutation.*CREATE TRIGGER trg_audit_events_no_truncate", "ALTER POLICY audit_insert_own_context"} {
		exec(statement)
	}
	check(migrateAuditEvents(db))
	exec("CREATE UNIQUE INDEX IF NOT EXISTS ix_iam_permissions_permission_code")
	check(migratePermissionIndexes(db))
	for _, statement := range []string{"CREATE TABLE IF NOT EXISTS app.jobs", "ix_app_jobs_status_scheduled", "ix_app_jobs_job_type", "ix_app_jobs_org"} {
		exec(statement)
	}
	check(migrateJobsTable(db))
	denied := errors.New("operation denied")
	for _, migration := range []struct {
		sql   string
		apply func(*gorm.DB) error
	}{
		{"CREATE SCHEMA IF NOT EXISTS iam", Migrate},
		{"ALTER TABLE audit.events", migrateAuditEvents},
		{"CREATE UNIQUE INDEX", migratePermissionIndexes},
		{"CREATE TABLE", migrateJobsTable},
	} {
		mock.ExpectExec(migration.sql).WillReturnError(denied)
		if err := migration.apply(db); !errors.Is(err, denied) {
			t.Fatalf("lost cause for %s: %v", migration.sql, err)
		}
	}
	check(nil)
}
