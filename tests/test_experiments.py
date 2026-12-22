import csv
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import audit
import lab
import plot_rates
import plot_w4
import report
import run
import saturation
import versions


def request(i, status="failed"):
    return dict(worker=i, seq=1, hash=f"{i:024x}", org=f"org{i}", txid=f"{i:064x}",
                planned=1000, sent=1000, final=1100, status=status)


def block(r, code, height=1, index=0):
    return dict(height=height, index=index, commit=1050, code=code, txid=r["txid"],
                org=r["org"], hash=r["hash"], round=r["seq"])


def message(r, error):
    return f"using arguments [{r['org']},{r['hash']},...]  with error: {error}\n"


class Campaign(unittest.TestCase):
    def test_round_and_final_totals_must_agree_with_client_counts(self):
        ok = "| upload | 1300 | 0 | 101 | 0.41 | 0.06 | 0.24 | 99 |".split("|")
        short = list(ok)
        short[2] = "1230"
        audit.check_totals([ok, ok], 1300, 0)
        with self.assertRaisesRegex(ValueError, "row 2.*Caliper 1230/0, clients 1300/0"):
            audit.check_totals([ok, short], 1300, 0)
        with self.assertRaisesRegex(ValueError, "row 1"):
            audit.check_totals([ok], 1299, 1)
        with self.assertRaisesRegex(ValueError, "Truncated"):
            audit.check_totals([ok[:4]], 1300, 0)
        with self.assertRaisesRegex(ValueError, "Missing"):
            audit.check_totals([], 1300, 0)

    def test_saturation_campaign(self):
        plan = run.schedule("saturation", 150200)
        self.assertEqual(len(plan), 12)
        self.assertEqual(sum(run.spec(t)["test"]["rounds"][0]["txNumber"] for t in plan), 157500)
        for rate in (150, 200):
            pairs = [t for t in plan if t["stages"] == [[75, rate]]]
            self.assertEqual(len(pairs), 6)
            for i in range(0, 6, 2):
                a, b = pairs[i:i+2]
                self.assertEqual(a["seed"], b["seed"])
                self.assertEqual(a["rep"], b["rep"])
                self.assertEqual({a["count"], b["count"]}, {10, 50})
                self.assertTrue(a["checkVersions"] and b["checkVersions"])
            self.assertNotEqual(pairs[0]["count"], pairs[2]["count"])
        probe = run.schedule("saturation", 7, rates=[175], counts=[10], reps=5)
        self.assertEqual(len(probe), 5)
        self.assertEqual(probe[0]["stages"], [[76,175]])
        self.assertEqual(probe[0]["warmup"], 16)
        self.assertEqual(run.spec(probe[0])["test"]["rounds"][0]["txNumber"], 13300)
        odd = run.schedule("saturation", 7, rates=[177], counts=[10], reps=1)[0]
        self.assertEqual(run.spec(odd)["test"]["rounds"][0]["txNumber"], 80*177)
        for rates in ([0], [150,150], [249], [300]):
            with self.assertRaises(ValueError):
                run.saturation_plan(1, rates, 1, [10])

    def test_w4_batch_handoff(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            previous = {"count": 10, "mode": "W4", "stages": [[1, 10]]}
            run.save(root / "plan.json", [previous])
            out = run.trial_dir(root, 1, previous)
            out.mkdir()
            run.save(out / "trial.json", previous)
            run.save(out / "result.json", {})
            run.save(out / "end.json", {"height": 20, "currentBlockHash": "h"})
            keys = ["w001"] + [f"w{i}001" for i in range(1, 10)]
            events = [dict(code=0, org=key, height=19, index=i) for i, key in enumerate(keys)]
            (out / "blocks.jsonl").write_text("\n".join(map(json.dumps, events)))
            with patch.object(run, "status", return_value={"height": 21, "previousBlockHash": "h"}):
                self.assertEqual(run.carry_versions(root, [previous]), {k: [19,i] for i,k in enumerate(keys)})
                with self.assertRaisesRegex(ValueError, "cover"):
                    run.carry_versions(root, [{"stages": [[2, 10]]}])
            with patch.object(run, "status", return_value={"height": 21, "previousBlockHash": "wrong"}):
                with self.assertRaisesRegex(ValueError, "gap"):
                    run.carry_versions(root, [previous])

    def test_saturation_criteria(self):
        def classify(committed, growth, last, clean=True):
            return saturation.classify(200, committed, growth, last, 200, clean)
        self.assertEqual(classify(200, [0]*4, 50), "tracking")
        self.assertEqual(classify(192, [10,30,80,360], 500), "mixed")
        self.assertEqual(classify(160, [500,800,600,500], 2600), "backlogged")
        self.assertEqual(classify(160, [700,1000,900,-200], 2600), "mixed")
        self.assertEqual(classify(160, [500,800,600,500], 2600, False), "review")
        self.assertEqual(saturation.classify(175, 170, [1]*4, 30, 200, True), "review")

    def test_segment_boundaries_include_warmup_outstanding(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            run.save(out / "trial.json", {"warmup": 15})
            run.save(out / "origin", 0)
            # A commit on a boundary belongs to the following half-open interval.
            (out/"joined.csv").write_text("sent,commit,code\n14000,15000,0\n15000,30000,0\n74000,75000,0\n")
            sample = {k: {"ledger_blockchain_height": 1} for k in ("orderer","peer1","peer2")}
            (out/"resources.jsonl").write_text("\n".join(json.dumps(dict(sample, time=i*15000))
                                                        for i in range(1,5)))
            row = dict(label="trial", mode="W4", seconds=60, uniqueKeys=3, n=3, versionedReads=3,
                       rate=150, count=10, rep=1, sentTPS=2/60, blockTPS=2/60, validTPS=2/60,
                       valid=3, peakLagBlocks=0, p95Ms=1, drainMs=0)
            result, windows = saturation.trace(out, row)
            self.assertEqual([w["committed"] for w in windows], [1,1,0,0])
            self.assertEqual([w["endBacklog"] for w in windows], [1,0,0,1])
            self.assertEqual(result["startBacklog"],1)
            self.assertEqual(result["endBacklog"],1)

    def test_w4_schedule_matches_preload(self):
        plan = run.schedule("w4", 402501)
        self.assertEqual(len(plan), 12)
        self.assertEqual([run.spec(t)["test"]["rounds"][0]["txNumber"]
                          for t in run.preload(402501)], [100, 18750])
        for i in range(3):
            group = plan[i*4:(i+1)*4]
            self.assertEqual({(t["mode"], t["count"]) for t in group},
                             {("W3", 10), ("W3", 50), ("W4", 10), ("W4", 50)})
            self.assertEqual(len({t["seed"] for t in group}), 1)
            self.assertTrue(all(t["checkVersions"] and t["warmup"] == 15 and
                                t["stages"] == [[75, 250]] and t["timeout"] == "4s" for t in group))
        with self.assertRaises(ValueError):
            run.spec(dict(plan[0], mode="W4", stages=[[410,100]]))

    def test_w4_audit_keys_and_gateway_log(self):
        rows = [dict(request(w), org=f"w{w or ''}001", hash=hashlib.sha256(
            f"42/{w}/1".encode()).hexdigest()[:24]) for w in range(10)]
        trial = dict(mode="W4", seed=42, stages=[[1,10]])
        audit.check_schedule(rows, trial, 1000)
        timed, rejected, _ = audit.errors([message(rows[0], "TimeoutError"),
                                          message(rows[1], "No valid responses from any peers.")])
        self.assertEqual(timed, {rows[0]["hash"]})
        self.assertEqual(rejected, {rows[1]["hash"]})
        rows[1]["org"] = rows[0]["org"]
        with self.assertRaises(ValueError):
            audit.check_schedule(rows, trial, 1000)

    def test_version_replay_only_advances_after_valid_writes(self):
        latest = {"org0": (5, 1)}
        tx = dict(org="org0", height=7, index=3, readBlock=5, readIndex=1, code=0)
        self.assertFalse(versions.check_version(tx, latest))
        self.assertTrue(versions.check_version(dict(tx, index=4, code=11), latest))
        self.assertTrue(versions.check_version(dict(tx, height=8, code=11), latest))
        self.assertEqual(latest["org0"], (7, 3))
        for bad in [dict(tx, height=8), dict(tx, org="missing"), dict(tx, height=9, readBlock=8)]:
            with self.assertRaises(ValueError):
                versions.check_version(bad, latest)

    def test_w4_gain_decomposition(self):
        common = dict(rep=1, rate=250, seed=42, count=10, timeout="4s", valid=1000,
                      versionedReads=18750, timeouts=0, peakLagBlocks=0, drainMs=0,
                      p95Ms=200, mvccPct=5, failPct=5)
        rows = [dict(common, mode="W3", label="W3", blockTPS=130, validTPS=5),
                dict(common, mode="W4", label="W4", blockTPS=120, validTPS=120)]
        pair, = report.paired(rows)
        self.assertEqual(pair["validTPSDelta"], 115)
        self.assertEqual(pair["blockTPSDelta"], -10)
        self.assertEqual(pair["avoidedInvalidTPS"], 125)

    def test_paired_randomized_blocks(self):
        for kind, size in [("p0", 36), ("screen", 72)]:
            plan = run.schedule(kind, 42)
            self.assertEqual(len(plan), size)
            self.assertEqual(run.schedule(kind, 42), plan)
            self.assertNotEqual(run.schedule(kind, 43), plan)
            for i in range(0, size, 6):
                group = plan[i:i+6]
                self.assertEqual(len({(t["rep"], t["seed"], t["stages"][0][1]) for t in group}), 1)
                self.assertEqual(len({(t["mode"], t["count"], t["timeout"]) for t in group}), 6)
            for t in plan:
                seconds, rate = t["stages"][0]
                self.assertEqual(run.spec(t)["test"]["rounds"][0]["txNumber"], 75 * rate)
                self.assertEqual(seconds-t["warmup"], 60)

    def test_no_truncated_quotas_or_external_paths(self):
        with self.assertRaises(ValueError):
            run.spec(dict(run.smoke("fixed"), stages=[[1, 51]]))
        with self.assertRaises(ValueError):
            run.campaign("p0", "../bad", 123)

    def test_all_statuses_and_late_timeout(self):
        rs = [request(i) for i in range(5)]
        txs = {r["txid"]: block(r, c) for r, c in zip(rs, [0, 11, 12])}
        log = message(rs[0], "TimeoutError") + message(rs[3], "No valid responses from any peers.")
        log += "    peer=undefined, status=grpc, message=Peer endorsements do not match\n"
        counts = audit.reconcile(rs, txs, log.splitlines())
        self.assertTrue(rs[3]["endorsementMismatch"])
        self.assertEqual(counts, dict(valid=1, mvcc=1, other=1, not_in_block=1, unknown=1))
        self.assertTrue(rs[0]["timeout"])
        self.assertEqual(rs[0]["result"], "valid")
        self.assertEqual(rs[4]["result"], "unknown")

    def test_disallow_ambiguous_or_false_success(self):
        ok = request(1, "success")
        for rows, txs in [
            ([ok], {}), ([ok], {ok["txid"]: block(ok, 11)}),
            ([ok, ok], {ok["txid"]: block(ok, 0)}),
            ([ok], {ok["txid"]: block(request(2), 0)}),
            ([], {ok["txid"]: block(ok, 0)}),
        ]:
            with self.assertRaises(ValueError):
                audit.reconcile(rows, txs, "")

    def test_quantiles(self):
        self.assertIsNone(audit.percentile([], 95))
        self.assertEqual(audit.percentile(list(range(1, 101)), 95), 95)

    def test_schedule_and_key_assignment(self):
        rows = [dict(request(w), org=f"org{w*10+1}", hash=hashlib.sha256(
            f"42/{w}/1".encode()).hexdigest()[:24]) for w in range(10)]
        t = dict(mode="W3", seed=42, stages=[[1,10]])
        audit.check_schedule(rows, t, 1000)
        for bad in [dict(org="org2"), dict(planned=999), dict(hash="0"), dict(worker=1)]:
            with self.assertRaises(ValueError):
                audit.check_schedule([dict(rows[0], **bad)] + rows[1:], t, 1000)

    def test_inflight_and_mvcc_by_block(self):
        rows = [request(1), dict(request(2), org="org1", sent=1050, final=1100),
                dict(request(3), org="org1", sent=1100, final=1200)]
        txs = {0: block(rows[0],0), 1: block(rows[1],11,1,1), 2: block(rows[2],11,2)}
        stats = audit.contention(rows, txs, 1000, 1150)
        self.assertEqual([stats[k] for k in ("peakSameKey", "keyOverlaps", "startQ", "endQ",
                                              "mvccSameBlock", "mvccCrossBlock")], [2,1,0,1,1,1])
        with self.assertRaises(ValueError):
            audit.contention(rows, {**txs, 1: block(rows[1],0,1,1)}, 1000, 1150)

    def test_pair_differences_and_missing_latency(self):
        def row(mode, seed, value):
            return dict(mode=mode, label=mode, rep=1, rate=100, seed=seed, count=10, timeout="4s",
                        validTPS=value, valid=value*60, p95Ms=None, mvccPct=4, failPct=5)
        rows = [row("W1", 42, 10), row("W2", 42, 15), row("W3", 56, 45)]
        pair, = report.paired(rows)
        self.assertEqual(pair["target"], "W2")
        self.assertEqual(pair["validTPSDelta"], 5)
        self.assertIsNone(pair["p95MsDelta"])
        with self.assertRaises(ValueError):
            report.paired(rows + [rows[0]])

    def test_replay_keeps_delayed_commit_after_timeout(self):
        rows = [dict(worker=0, seq=1, sent=0, final=50, commit=200),
                dict(worker=1, seq=1, sent=0, final=50, commit=200),
                dict(worker=0, seq=11, sent=100, final=140, commit=""),
                dict(worker=0, seq=21, sent=150, final=170, commit=165)]
        self.assertEqual(report.replay(rows, 100), (0,2))
        self.assertEqual(report.replay(rows, 1000), (0,0))
        with self.assertRaises(ValueError):
            report.replay(rows, 11)

    def test_reject_standby_gap(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "resources.jsonl").write_text('{"time": 0}\n{"time": 10001}\n')
            with self.assertRaisesRegex(ValueError, "standby"):
                audit.resources(out, 0, 20000)

    def test_lock_releases_on_exception(self):
        with TemporaryDirectory() as tmp, patch.object(lab, "LAB", Path(tmp)):
            with self.assertRaisesRegex(RuntimeError, "Another experiment"):
                with lab.exclusive(), lab.exclusive():
                    self.fail("Concurrent access")
            with lab.exclusive():
                pass

    def test_resume_does_not_reset_another_run(self):
        with TemporaryDirectory() as tmp, patch.object(run, "RUNS", Path(tmp)), \
                patch.object(lab, "batch_network"), patch.object(report, "report"), \
                patch.object(run, "check_space"), \
                patch.object(run, "manifest", return_value={"sha256": {}}), \
                patch.object(run, "batch", return_value=1) as batch, patch.object(run, "status"), \
                patch.object(run, "run", return_value={"valid": 400}) as execute:
            hashes = run.manifest()["sha256"]
            for key in ("experiments/pace.js", "experiments/workload.js", ".deps/caliper/package-lock.json",
                        ".lab/builder/fedchain", ".lab/builder/bin/run"):
                hashes[key] = "abc"
            folder = Path(tmp) / "check"
            plan = run.schedule("fixed", 42)
            out = run.trial_dir(folder, 1, plan[0])
            out.mkdir(parents=True)
            run.save(folder / "plan.json", plan)
            run.save(folder / "manifest.json", run.manifest())
            run.save(out / "trial.json", plan[0])
            with self.assertRaisesRegex(ValueError, "retry-incomplete"):
                run.campaign("fixed", "check", 42)
            with self.assertRaisesRegex(ValueError, "Schedule changed"):
                run.campaign("fixed", "check", 43)
            batch.assert_not_called()
            execute.assert_not_called()
            run.campaign("fixed", "check", 42, retry=True)
            execute.assert_called_once_with(out, plan[0])
            batch.assert_called_once_with(10, "4s")
            archived, = folder.glob("interrupted-*/trial.json")
            self.assertEqual(audit.read(archived), plan[0])

    def test_require_synced_orderer_and_hashes(self):
        peer = 'Blockchain info: {"height": 2, "currentBlockHash": "foo"}' + "\n"
        with patch.object(lab, "output", return_value=peer*2) as query, \
                patch("urllib.request.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b'ledger_blockchain_height{channel="mychannel"} 3'
            with self.assertRaises(RuntimeError):
                lab.status(timeout=0)
            response.read.return_value = b'ledger_blockchain_height{channel="mychannel"} 2'
            self.assertEqual(lab.status(timeout=0)["height"], 2)
            query.return_value = peer + peer.replace("foo", "bar")
            with self.assertRaises(RuntimeError):
                lab.status(timeout=0)

    def test_restarted_channel_must_elect_a_leader(self):
        with TemporaryDirectory() as tmp, patch.object(lab, "LAB", Path(tmp)), \
                patch("urllib.request.build_opener") as opener, patch.object(lab, "output") as ping, \
                patch("time.sleep") as sleep:
            (Path(tmp) / "initialized").touch()
            system = b'consensus_etcdraft_is_leader{channel="system-channel"} 1\n'
            channel = b'consensus_etcdraft_is_leader{channel="mychannel"} '
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.side_effect = [system, system + channel + b"0", system + channel + b"1"]
            lab.ready()
            self.assertEqual(sleep.call_count, 2)
            ping.assert_called_once_with(*lab.TOOLS, "ready")

    def test_published_saturation(self):
        base = lab.ROOT / "docs/results/saturation-01"

        def table(name):
            with (base / (name + ".csv")).open(encoding="utf8", newline="") as f:
                return list(csv.DictReader(f))

        batches = audit.read(base / "environment.json")["batches"]
        self.assertEqual(batches["saturation-01"]["plan"], run.schedule("saturation", 150200))
        self.assertEqual(batches["saturation-175"]["plan"],
                         run.schedule("saturation", 175002, rates=[175], counts=[10], reps=5))
        trials = table("trials")
        new = [r for r in trials if not batches[r["batch"]]["reference"]]
        self.assertEqual((len(new), len(trials), len(table("pairs"))), (17, 23, 6))
        self.assertEqual(sum(int(r["n"]) for r in new), 224000)
        heights = table("heights")
        self.assertEqual(len(heights), len(new))
        for r, h in zip(new, heights):
            self.assertEqual((r["label"], r["batch"]), (h["label"], h["batch"]))
            self.assertEqual(int(h["endHeight"])-int(h["startHeight"]), int(r["blocks"]))
            self.assertEqual(r["n"], r["valid"])
            self.assertEqual(r["n"], r["uniqueKeys"])
            self.assertEqual(r["n"], r["versionedReads"])
            self.assertEqual(r["timeouts"], "0")
        self.assertEqual(heights[11]["endBlockHash"], heights[12]["startBlockHash"])
        backlog = table("backlog")
        segments = table("segments")
        self.assertEqual(len(backlog), len(trials))
        self.assertEqual(len(segments), 4*len(trials))
        for i, (row, t) in enumerate(zip(backlog, trials)):
            group = segments[4*i:4*i+4]
            self.assertEqual(row["blockTPS"], t["blockTPS"])
            self.assertEqual(row["startBacklog"], group[0]["startBacklog"])
            self.assertEqual(row["endBacklog"], group[-1]["endBacklog"])
            for w in group:
                self.assertEqual((w["batch"], w["label"]), (row["batch"], row["label"]))
                self.assertEqual(int(w["endBacklog"])-int(w["startBacklog"]),
                                 int(w["sentInLedger"])-int(w["committed"]))
            self.assertAlmostEqual(sum(int(w["committed"]) for w in group)/60, float(row["blockTPS"]), 5)
            self.assertEqual(row["state"], saturation.classify(
                float(row["sentTPS"]), float(t["blockTPS"]), [int(w["growth"]) for w in group],
                int(row["endBacklog"]), int(row["rate"]), t["valid"] == t["n"]))
        for c in table("capacity"):
            match = [b for b in backlog if (b["rate"], b["count"]) == (c["rate"], c["count"])]
            self.assertEqual(len(match), int(c["reps"]))
            for state in ("tracking", "mixed", "backlogged", "review"):
                self.assertEqual(int(c[state]), sum(b["state"] == state for b in match))
            self.assertAlmostEqual(float(c["blockTPSMean"]),
                                   sum(float(b["blockTPS"]) for b in match)/len(match), delta=1e-5)
        self.assertEqual(plot_rates.render(backlog), (base / "rates.svg").read_text(encoding="utf8"))

    def test_published_p0_data(self):
        base = lab.ROOT / "docs/results/p0-01"
        plan = run.schedule("p0", audit.read(base / "environment.json")["seed"])
        def table(name):
            with (base / (name + ".csv")).open(encoding="utf8", newline="") as f:
                return list(csv.DictReader(f))
        rows = table("trials")
        heights = table("heights")
        self.assertEqual(len(rows), len(plan))
        self.assertEqual(len(heights), len(plan))
        self.assertEqual(sum(int(r["n"]) for r in rows), 472500)
        for i, (trial, row, height) in enumerate(zip(plan, rows, heights), 1):
            self.assertEqual(row["label"], run.trial_dir(base, i, trial).name)
            self.assertEqual(row["label"], height["label"])
            self.assertEqual(int(row["seed"]), trial["seed"])
            self.assertEqual(int(row["blocks"]), int(height["endHeight"])-int(height["startHeight"]))
            self.assertEqual(int(row["unknown"]), 0)
            self.assertEqual(int(row["n"]), sum(int(row[k]) for k in
                                                ["valid", "mvcc", "other", "notInBlock", "unknown"]))
            self.assertEqual(int(row["mvcc"]), int(row["mvccSameBlock"])+int(row["mvccCrossBlock"]))
        self.assertEqual(len(table("pairs")), 42)
        for group in table("groups"):
            matches = [r for r in rows if all(r[k] == group[k] for k in ("mode", "rate", "count"))]
            self.assertEqual(len(matches), 3)
            for key in ("validTPS", "validPct", "mvccPct", "p95Ms"):
                self.assertAlmostEqual(float(group[key+"Mean"]), sum(float(r[key]) for r in matches)/3,
                                       delta=0.00002)

    def test_published_w4_data(self):
        base = lab.ROOT / "docs/results/w4-01"
        def table(name):
            with (base / (name + ".csv")).open(encoding="utf8", newline="") as f:
                return list(csv.DictReader(f))
        rows = table("trials")
        plan = run.schedule("w4", audit.read(base / "environment.json")["seed"])
        self.assertEqual(len(rows), len(plan))
        self.assertEqual(sum(int(r["n"]) for r in rows), 225000)
        self.assertEqual(sum(int(r["valid"]) for r in table("preload")), 18850)
        versions_by_label = {r["label"]: r for r in table("versions")}
        lookup = {r["label"]: r for r in rows}
        for i, (r, t) in enumerate(zip(rows, plan), 1):
            self.assertEqual(r["label"], run.trial_dir(base, i, t).name)
            self.assertEqual(int(r["seed"]), t["seed"])
            self.assertEqual(int(r["uniqueKeys"]), 100 if r["mode"] == "W3" else 18750)
            self.assertEqual(int(r["unknown"]), 0)
            v = versions_by_label[r["label"]]
            self.assertEqual(v["staleReads"], r["mvcc"])
            self.assertEqual(int(v["reads"]), sum(int(r[k]) for k in ("valid", "mvcc", "other")))
            self.assertEqual(int(v["reads"])+int(r["notInBlock"]), int(r["n"]))
        pairs = table("pairs")
        self.assertEqual(len(pairs), 12)
        for p in pairs:
            a, b = lookup[p["target"]], lookup[p["base"]]
            self.assertEqual(a["seed"], b["seed"])
            self.assertAlmostEqual(float(p["validTPSDelta"]), float(a["validTPS"])-float(b["validTPS"]),
                                   delta=0.00002)
            self.assertAlmostEqual(float(p["validTPSDelta"]),
                                   float(p["blockTPSDelta"])+float(p["avoidedInvalidTPS"]), delta=0.00002)
        self.assertEqual(len(table("recheck-trials")), 2)
        self.assertEqual(table("recheck-heights")[0]["endBlockHash"],
                         table("recheck-heights")[1]["startBlockHash"])
        self.assertEqual(plot_w4.render(table("groups")), (base/"throughput.svg").read_text(encoding="utf8"))

    def test_ledger_config_boundary(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            run.save(out / "start.json", {"height": 1})
            run.save(out / "end.json", {"height": 3})
            run.save(out / "events.json", [{"block": 1, "count": 2, "timeout": "200ms"}])
            (out / "peer.log").write_text("".join(
                f"1970-01-01 00:00:0{i}.500 UTC [mychannel] Committed block [{i}] with {i} transaction(s)\n"
                for i in [1,2]))
            rows = [dict(height=1, code=0, count=2, timeout="200ms"),
                    block(request(1), 0, 2, 0), block(request(2), 11, 2, 1)]
            path = out / "blocks.jsonl"
            path.write_text("\n".join(map(json.dumps, rows)))
            trial = dict(count=1)
            txs, events, sizes = audit.ledger(out, trial)
            self.assertEqual(len(txs), 2)
            self.assertEqual(events[0]["effective"], 1500)
            self.assertEqual(sizes, {2: 2})
            for altered in (rows[:-1], [dict(rows[0], timeout="4s"), *rows[1:]],
                            [*rows,rows[-1]], rows[::-1]):
                path.write_text("\n".join(map(json.dumps, altered)))
                with self.assertRaises(ValueError):
                    audit.ledger(out, trial)


if __name__ == "__main__":
    unittest.main()
