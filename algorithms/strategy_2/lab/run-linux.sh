#!/usr/bin/env bash
# Run as an ordinary user inside a fresh systemd service delegated for this batch.
set -euo pipefail
umask 077
[[ $EUID != 0 ]] || exit 1
here=$(cd "$(dirname "$0")" && pwd -P)
kun=$(cd "$here/../../.." && pwd -P)
cd "${S2_NATIVE_ROOT:?point this at a clean native Fabric harness}"
deps=$PWD/.deps/native
tools=$deps/fabric-2.2.15-go1.21.6-node20.19.5-jq1.7.1
export FEDCHAIN_NATIVE_CONFIG=$tools/config
export PATH=$tools/node/bin:$tools/go/bin:$tools/bin:$PATH
export GOENV=off GOTOOLCHAIN=local GOTELEMETRY=off GOPATH=$deps/gopath GOCACHE=$deps/gocache
export PYTHONPATH="$kun:$PWD/experiments"
unset GOROOT
p=/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)
[[ $p == /sys/fs/cgroup/system.slice/*.service && -w $p/cgroup.subtree_control ]]
mkdir "$p/normal"
echo 0 > "$p/normal/cgroup.procs"
echo +cpu > "$p/cgroup.subtree_control"
echo +cpuset > "$p/cgroup.subtree_control"
export S2_CGROUP="$p/orderer"
mkdir "$S2_CGROUP"
echo 15000 100000 > "$S2_CGROUP/cpu.max"
echo 2 > "$S2_CGROUP/cpuset.cpus"
exec python3 -uB "$here/campaign.py" "$@"
