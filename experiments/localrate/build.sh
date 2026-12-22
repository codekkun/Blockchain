#!/bin/bash
set -euo pipefail
mkdir /tmp/fabric
cd /tmp/fabric
tar -xzf /out/fabric.tar.gz --strip-components=1
git apply /src/chain.patch
dst=orderer/consensus/etcdraft
cp /src/cutter*.go "$dst/"
gofmt -w "$dst"/cutter*.go
export CGO_ENABLED=0 GOFLAGS=-mod=vendor
go version
go test -count=1 -run '^TestLocal' ./"$dst"
meta=github.com/hyperledger/fabric/common/metadata
go build -trimpath -buildvcs=false -ldflags "-X $meta.Version=2.2.15 -X $meta.CommitSHA=79c8cc2-local" -o /out/orderer-adaptive ./cmd/orderer
/out/orderer-adaptive version
sha256sum /out/orderer-adaptive
