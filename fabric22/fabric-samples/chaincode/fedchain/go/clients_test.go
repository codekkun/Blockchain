package main

import (
	"encoding/json"
	"reflect"
	"strconv"
	"testing"

	"github.com/golang/protobuf/ptypes/timestamp"
	"github.com/hyperledger/fabric-chaincode-go/shimtest"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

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
