"""KUN fixed-rate upload and causal 2 s client windows on the Linux Fabric host."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess

import lab

WORKERS = 10
# KUN upstream/checksums.json uses CRLF. Compare with those endings on Linux too.
UPLOAD_SHA256 = "fea1772714c5d2ad245833f793ff4fab329e889b94c854abc0be911f9f8802e7"


def spec(rate, seconds):
    if rate <= 0 or seconds <= 0:
        raise ValueError("Positive TPS and duration required")
    source = lab.ROOT / "fabric22/fabric-samples/caliper-workspace/workload/upload.js"
    if hashlib.sha256(source.read_text().replace("\n", "\r\n").encode()).hexdigest() != UPLOAD_SHA256:
        raise ValueError("Unexpected FedChain upload.js")
    return {"test": {
        "name": "FedChain",
        "description": "Original round-robin model uploads",
        "workers": {"type": "local", "number": WORKERS},
        "rounds": [{"label": "upload", "txDuration": seconds,
                    "rateControl": {"type": "fixed-rate", "opts": {"tps": rate}},
                    "workload": {"module": str(source), "arguments": {"contractId": "fedchain"}}}]
    }}


class Stream:
    def __init__(self, out):
        self.out = out
        self._start = None
        self._positions = {}
        self._sent = {}
        self._done = {}

    def origin(self):
        if self._start is None:
            workers = list(self.out.glob("start-*.txt"))
            if len(workers) != WORKERS:
                return None
            starts = [p.read_text().strip() for p in workers]
            if not all(starts):
                return None
            self._start = min(map(int, starts))
        return self._start

    def _read(self, final=False):
        for path in self.out.glob("tx-*.jsonl"):
            with path.open("rb") as stream:
                stream.seek(self._positions.get(path, 0))
                for line in stream:
                    if not line.endswith(b"\n"):
                        if final:
                            raise ValueError("Truncated client record")
                        break
                    row = json.loads(line)
                    txid, when = row[:2]
                    if len(row) == 4 and txid not in self._sent:
                        self._sent[txid] = when
                    elif len(row) == 6 and txid in self._sent and txid not in self._done:
                        self._done[txid] = (when, row[2])
                    else:
                        raise ValueError("Malformed, unmatched or duplicate SDK record")
                    self._positions[path] = stream.tell()

    def sample(self, tick):
        """Observed [tick-2s, tick) input TPS, mean confirmed seconds and outstanding count."""
        self._read()
        left = tick - 2000
        times = [end - self._sent[k] for k, (end, status) in self._done.items()
                 if left <= end < tick and status not in ("ERROR", "TIMEOUT")]
        sent = sum(left <= t < tick for t in self._sent.values())
        pending = (sum(t < tick for t in self._sent.values()) -
                   sum(end < tick for end, _ in self._done.values()))
        return sent / 2, sum(times) / (1000 * len(times)) if times else None, pending

    def finish(self):
        self._read(final=True)
        origin = self.origin()
        workers = {p.stem[3:] for p in self._positions}
        if origin is None or workers != {p.stem[6:] for p in self.out.glob("start-*.txt")}:
            raise RuntimeError("Incomplete set of worker starts or SDK records")
        if len(workers) != WORKERS or self._sent.keys() != self._done.keys():
            raise RuntimeError("Incomplete SDK event capture")
        (self.out / "origin").write_text(str(origin))
        return origin


@contextmanager
def launch(out, rate, seconds):
    out = Path(out).resolve()
    config = out / "test.json"
    with config.open("x") as fp:
        json.dump(spec(rate, seconds), fp, indent=2)
    env = lab.node_env(FCF_DIR=str(out))
    env["NODE_OPTIONS"] += ' --require="' + str(Path(__file__).with_name("trace.cjs").resolve()) + '"'
    cmd = ["node", str(lab.MODULES / "@hyperledger/caliper-cli/caliper.js"), "launch", "manager",
           "--caliper-workspace", ".", "--caliper-networkconfig", str(lab.LAB / "network.json"),
           "--caliper-benchconfig", str(config), "--caliper-flow-only-test",
           "--caliper-fabric-gateway-enabled", "--caliper-report-path", str(out / "caliper.html")]
    with (out / "caliper.log").open("xb") as log:
        proc = subprocess.Popen(cmd, cwd=lab.MODULES.parent, env=env, stdout=log,
                                stderr=subprocess.STDOUT, start_new_session=True)
        try:
            yield proc, Stream(out)
            if proc.poll() != 0 or not (out / "caliper.html").is_file():
                raise RuntimeError(f"Caliper failed; inspect {out / 'caliper.log'}")
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
