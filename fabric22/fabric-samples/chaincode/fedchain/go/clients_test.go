package main

import (
	"encoding/json"
	"errors"
	"math"
	"reflect"
	"strconv"
	"testing"

	"github.com/golang/protobuf/ptypes/timestamp"
	"github.com/hyperledger/fabric-chaincode-go/shimtest"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

type failingStub struct {
	*shimtest.MockStub
	failRead bool
	failKey  string
}

func (s *failingStub) GetState(key string) ([]byte, error) {
	if s.failRead {
		return nil, errors.New("read failed")
	}
	return s.MockStub.GetState(key)
}

func (s *failingStub) PutState(key string, value []byte) error {
	if key == s.failKey {
		return errors.New("write failed")
	}
	return s.MockStub.PutState(key, value)
}

func TestRegistrationHistory(t *testing.T) {
	s := new(SmartContract)
	stub := shimtest.NewMockStub("fedchain", nil)
	ctx := new(contractapi.TransactionContext)
	ctx.SetStub(stub)
	for i, hash := range []string{"first", "second"} {
		stub.MockTransactionStart(hash)
		if err := s.UpdateLocalModel(ctx, "w001", hash, "./model", i+1, "123", []float32{1}); err != nil {
			t.Fatal(err)
		}
		stub.MockTransactionEnd(hash)
		m, err := s.GetLocalModelMetaInfo(ctx, "w001")
		if err != nil || m.CurHashId != hash || m.LocalModelBlock.PrevHashId != []string{"", "first"}[i] || m.Round != i+1 {
			t.Fatalf("unexpected history: %+v %v", m, err)
		}
	}
}

func TestRejectInvalidRegistration(t *testing.T) {
	s := new(SmartContract)
	stub := &failingStub{MockStub: shimtest.NewMockStub("fedchain", nil)}
	stub.MockTransactionStart("update")
	defer stub.MockTransactionEnd("update")
	ctx := new(contractapi.TransactionContext)
	ctx.SetStub(stub)
	for _, tc := range []struct {
		old      string
		readFail bool
		value    float32
	}{
		{"broken", false, 1}, {"null", false, 1}, {"{}", false, 1},
		{"", true, 1}, {"", false, float32(math.NaN())},
	} {
		delete(stub.State, "w001")
		if tc.old != "" {
			stub.State["w001"] = []byte(tc.old)
		}
		stub.failRead = tc.readFail
		err := s.UpdateLocalModel(ctx, "w001", "next", "url", 1, "123", []float32{tc.value})
		if err == nil || string(stub.State["w001"]) != tc.old {
			t.Fatalf("invalid update changed the state: %+v", tc)
		}
	}
	stub.failRead, stub.failKey = false, "org1"
	if err := s.InitLedger(ctx); err == nil {
		t.Fatal("ledger initialization swallowed a failed write")
	}
	if err := s.UpdateLocalModel(ctx, "org1", "next", "url", 1, "123", []float32{1}); err == nil {
		t.Fatal("registration swallowed a failed write")
	}
}

func TestInitialization(t *testing.T) {
	initialize := func() map[string][]byte {
		stub := shimtest.NewMockStub("fedchain", nil)
		stub.MockTransactionStart("init")
		defer stub.MockTransactionEnd("init")
		stub.TxTimestamp = &timestamp.Timestamp{Seconds: 1704067200}
		ctx := new(contractapi.TransactionContext)
		ctx.SetStub(stub)
		if err := new(SmartContract).InitLedger(ctx); err != nil {
			t.Fatal(err)
		}
		return stub.State
	}
	a, b := initialize(), initialize()
	if !reflect.DeepEqual(a, b) {
		t.Fatal("two endorsers disagree")
	}
	for i := 0; i < clientNum; i++ {
		var local LocalModelMetaInfo
		if err := json.Unmarshal(a["org"+strconv.Itoa(i)], &local); err != nil {
			t.Fatal(err)
		}
		if local.LocalModelBlock.Timestamp != "2024-01-01 00:00:00" || local.CurHashId != "0" || local.SparseVector == nil {
			t.Fatalf("bad initial state for org%d: %+v", i, local)
		}
	}
	if _, ok := a["org"+strconv.Itoa(clientNum)]; ok {
		t.Fatal("unexpected extra client")
	}
	var matrix GlobalSimilarityMatrix
	if err := json.Unmarshal(a["similarityMatrix"], &matrix); err != nil {
		t.Fatal(err)
	}
	if len(matrix.SimilarityMatrix) != clientNum {
		t.Fatal("wrong matrix size")
	}
	for i, row := range matrix.SimilarityMatrix {
		if len(row) != clientNum || row[i] != 0 {
			t.Fatalf("bad row %d", i)
		}
	}
}
