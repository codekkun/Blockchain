FROM hyperledger/fabric-ccenv:2.2.15 AS compile
USER root
COPY fedchain.tar.gz /tmp/
WORKDIR /build
RUN tar xzf /tmp/fedchain.tar.gz code.tar.gz && tar xzf code.tar.gz && cd src && CGO_ENABLED=0 GOPROXY=off go build -mod=vendor -o /tmp/chaincode .
FROM hyperledger/fabric-baseos:2.2.15
COPY --from=compile /tmp/chaincode /usr/local/bin/chaincode
