package adapters

import (
	"context"
	"errors"
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/ai"
	pb "github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/ai/forecast/v1"
	"github.com/google/uuid"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"net"
	"testing"
	"time"
)

type localForecast struct {
	pb.UnimplementedForecastServiceServer
	result uuid.UUID
	cutoff time.Time
}

func (s localForecast) GetModelInfo(context.Context, *pb.GetModelInfoRequest) (*pb.GetModelInfoResponse, error) {
	return &pb.GetModelInfoResponse{Ready: true, HorizonMinutes: 60}, nil
}
func (s localForecast) Predict(_ context.Context, r *pb.PredictRequest) (*pb.PredictResponse, error) {
	if r.Target != "target_cpu_avg_next1h" || r.HorizonMinutes != 60 || !r.CutoffTime.AsTime().Equal(s.cutoff) {
		return nil, status.Error(codes.InvalidArgument, "wrong hourly contract")
	}
	switch r.RequestId {
	case "missing":
		return nil, status.Error(codes.NotFound, "unknown resource")
	case "offline":
		return &pb.PredictResponse{Status: "unavailable"}, nil
	case "unpersisted":
		return &pb.PredictResponse{Status: "ok"}, nil
	case "invalid":
		return &pb.PredictResponse{Status: "ok", ForecastUid: "bad"}, nil
	}
	return &pb.PredictResponse{Status: "ok", ForecastUid: s.result.String()}, nil
}
func (localForecast) Train(_ context.Context, r *pb.TrainRequest) (*pb.TrainResponse, error) {
	if r.Target != "target_storage_next1h" || r.Hours != 48 {
		return nil, status.Error(codes.InvalidArgument, "invalid training parameters")
	}
	return &pb.TrainResponse{}, nil
}

func TestForecastRPC(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	server := grpc.NewServer()
	fixture := localForecast{result: uuid.New(), cutoff: time.Now().UTC().Truncate(time.Hour)}
	pb.RegisterForecastServiceServer(server, fixture)
	go server.Serve(listener)
	defer server.Stop()
	client, err := NewGRPCMLClient(listener.Addr().String(), 5*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()
	ctx := t.Context()
	if err := client.ValidateContract(ctx); err != nil {
		t.Fatal(err)
	}
	req := ai.ForecastRequest{ResourceUID: uuid.New(), TargetMetric: "cpu_avg", StepUnit: "1h", HorizonSteps: 1, PeriodStartUTC: fixture.cutoff.Add(time.Hour)}
	got, err := client.Forecast(ctx, req)
	if err != nil || got != fixture.result {
		t.Fatal(got, err)
	}
	for id, want := range map[string]error{"missing": ai.ErrNotFound, "offline": ai.ErrMLUnavailable, "unpersisted": ai.ErrMLUnavailable, "invalid": ai.ErrMLUnavailable} {
		req.RequestID = id
		if got, err := client.Forecast(ctx, req); got != uuid.Nil || !errors.Is(err, want) {
			t.Fatal(id, got, err)
		}
	}
	version := int64(3)
	for _, change := range []func(*ai.ForecastRequest){
		func(q *ai.ForecastRequest) { q.ResourceUID = uuid.Nil },
		func(q *ai.ForecastRequest) { q.TargetMetric = "" },
		func(q *ai.ForecastRequest) { q.TargetMetric = "unknown" },
		func(q *ai.ForecastRequest) { q.HorizonSteps = 0 },
		func(q *ai.ForecastRequest) { q.StepUnit = "1d" },
		func(q *ai.ForecastRequest) { q.ModelVersionID = &version },
	} {
		invalid := req
		change(&invalid)
		if _, err := client.Forecast(ctx, invalid); !errors.Is(err, ai.ErrInvalidQuery) {
			t.Fatal(invalid, err)
		}
	}
	if _, err := client.Train(ctx, req.ResourceUID, "storage_used_bytes", "model", "1", "ridge", 48); err != nil {
		t.Fatal(err)
	}
	if _, err := client.Train(ctx, req.ResourceUID, "storage_used_bytes", "model", "1", "ridge", 0); !errors.Is(err, ai.ErrInvalidQuery) {
		t.Fatal(err)
	}
}
