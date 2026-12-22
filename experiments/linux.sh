#!/usr/bin/env bash
# Install a project-local Linux/amd64 toolchain or run a measurement with it.
# Invoked as "bash experiments/linux.sh ...". Does not modify any shell profile.
set -euo pipefail
umask 077
die() { printf '%s\n' "$*" >&2; exit 1; }
[[ $(uname -s) == Linux && $(uname -m) == x86_64 ]] || die "Requires Linux x86_64 (including WSL2)"
(( EUID != 0 )) || die "Use a non-root Linux account"
root=$(cd "$(dirname "$0")/.." && pwd -P)
cd "$root"
deps="$root/.deps"
base="$deps/native"
tools="$base/fabric-2.2.15-go1.21.6-node20.19.5-jq1.7.1"
caliper="$deps/caliper"

# Only use project-owned dependency directories. Never follow a redirected installer path.
for d in "$deps" "$base" "$tools" "$caliper" "$caliper/node_modules" "$base/files"; do
    [[ ! -L "$d" ]] || die "Refusing symlink at $d"
done
[[ -f "$caliper/package-lock.json" ]] || die "Missing Caliper lockfile"
python3 -c 'import sys; sys.exit(sys.version_info < (3,10))' || die "Requires Python 3.10 or newer"

download() {
    local file="$base/files/$1" expected=$2 url=$3 temp
    [[ ! -L "$file" ]] || die "Refusing symlink at $file"
    if [[ ! -e "$file" ]]; then
        temp=$(mktemp "$base/files/partial.XXXXXXXX")
        curl --fail --location --retry 3 --proto '=https' --proto-redir '=https' --output "$temp" "$url"
        [[ $(sha256sum "$temp" | cut -d' ' -f1) == "$expected" ]] || die "Checksum mismatch for $1"
        mv -T --no-clobber -- "$temp" "$file"
    fi
    [[ -f "$file" && $(sha256sum "$file" | cut -d' ' -f1) == "$expected" ]] || die "Unexpected file at $file"
}

install_binaries() {
    [[ ! -e "$tools" ]] || return 0
    mkdir -p "$base/files"
    download fabric.tgz ba6554e1b33de9b10c0d3ee1aeb4ca34b3ecc4b9f00756e8a2298325d9ee0760 \
        https://github.com/hyperledger/fabric/releases/download/v2.2.15/hyperledger-fabric-linux-amd64-2.2.15.tar.gz
    download go.tgz 3f934f40ac360b9c01f616a9aa1796d227d8b0328bf64cb045c7b8c4ee9caea4 \
        https://go.dev/dl/go1.21.6.linux-amd64.tar.gz
    download node.tar.xz 315046739a513a70e03a4a55a8afda8cf979f30852e576075c340084e3f8ac0f \
        https://nodejs.org/dist/v20.19.5/node-v20.19.5-linux-x64.tar.xz
    download jq-linux-amd64 5942c9b0934e510ee61eb3e30273f1b3fe2590df93933a93d7c58b81d19c8ff5 \
        https://github.com/jqlang/jq/releases/download/jq-1.7.1/jq-linux-amd64
    local stage
    stage=$(mktemp -d "$base/unpack.XXXXXXXX")
    tar -xzf "$base/files/fabric.tgz" --no-same-owner -C "$stage"
    tar -xzf "$base/files/go.tgz" --no-same-owner -C "$stage"
    mkdir "$stage/node"
    tar -xJf "$base/files/node.tar.xz" --no-same-owner --strip-components=1 -C "$stage/node"
    install -m 700 "$base/files/jq-linux-amd64" "$stage/bin/jq"
    [[ $(realpath "$stage") == "$stage" && $(realpath "$base") == "$base" ]] || die "Unexpected tool path"
    mv -T --no-clobber -- "$stage" "$tools"
}

case "${1:-}" in
    setup)
        for tool in curl tar xz git sha256sum flock; do
            command -v "$tool" >/dev/null || die "Missing dependency: $tool"
        done
        [[ ! -L .native-lab && ! -L .native-lab/operation.lock && ! -L "$base/setup.lock" ]] || die "Refusing redirected lock"
        mkdir -p "$base" .native-lab
        exec 8>>.native-lab/operation.lock
        flock -n 8 || die "A native run is active"
        exec 9>>"$base/setup.lock"
        flock -n 9 || die "Another installation is in progress"
        install_binaries
        ;;
    check|quick.py|run.py|study.py|drain.py|rush.py|dynamic.py|lab.py|report.py) ;;
    *) die "usage: bash experiments/linux.sh setup|check|quick.py|run.py|study.py|drain.py|rush.py|dynamic.py|lab.py|report.py [arguments]" ;;
esac
for f in bin/peer bin/orderer bin/jq bin/configtxlator bin/configtxgen bin/cryptogen go/bin/go node/bin/node node/bin/npm; do
    [[ -x "$tools/$f" ]] || die "Missing $f. Run bash experiments/linux.sh setup first."
done
export FEDCHAIN_NATIVE_CONFIG="$tools/config"
export PATH="$tools/node/bin:$tools/go/bin:$tools/bin:$PATH"
export GOENV=off GOTOOLCHAIN=local GOTELEMETRY=off GOPATH="$base/gopath" GOCACHE="$base/gocache"
export npm_config_cache="$base/npmcache"
unset GOROOT
if [[ $1 == setup ]]; then
    npm --prefix "$caliper" ci --ignore-scripts --no-audit --no-fund
    (cd fabric22/fabric-samples/chaincode/fedchain/go && go mod download && go mod verify)
    echo "Toolchain ready. Run bash experiments/linux.sh check to check network prerequisites."
elif [[ $1 == check ]]; then
    PYTHONPATH="$root/experiments" python3 -c 'import native; native.preflight(); print(native.versions()["fabric"].splitlines()[1])'
    node --version
    go version
    jq --version
    [[ -f "$caliper/node_modules/@hyperledger/caliper-cli/caliper.js" ]] || die "Missing Caliper. Run setup."
    git rev-parse --verify HEAD
    git status --short
else
    driver=$1
    shift
    exec python3 -u "experiments/$driver" "$@"
fi
