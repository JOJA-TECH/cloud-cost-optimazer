package jobs

import (
	"errors"
	"testing"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/google/uuid"
	"gorm.io/driver/postgres"
	"gorm.io/gorm"
)

func TestClaimTransaction(t *testing.T) {
	conn, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	db, err := gorm.Open(postgres.New(postgres.Config{Conn: conn}), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	repo := NewRepository(db)
	id := uuid.New()
	unavailable := errors.New("unavailable")
	for _, want := range []error{nil, ErrNoJobsAvailable, unavailable} {
		mock.ExpectBegin()
		q := mock.ExpectQuery(`UPDATE app\.jobs .*FOR UPDATE SKIP LOCKED.*RETURNING id`).WithArgs(JobStatusRunning, JobStatusQueued)
		rows := sqlmock.NewRows([]string{"id", "status", "attempts"})
		switch want {
		case nil:
			q.WillReturnRows(rows.AddRow(id.String(), JobStatusRunning, 2))
			mock.ExpectCommit()
		case ErrNoJobsAvailable:
			q.WillReturnRows(rows)
			mock.ExpectRollback()
		default:
			q.WillReturnError(want)
			mock.ExpectRollback()
		}
		job, err := repo.Claim(t.Context())
		if !errors.Is(err, want) {
			t.Fatal(err, want)
		}
		if want == nil && (job.ID != id || job.Status != JobStatusRunning || job.Attempts != 2) {
			t.Fatal(job)
		}
		if err := mock.ExpectationsWereMet(); err != nil {
			t.Fatal(err)
		}
	}
}
