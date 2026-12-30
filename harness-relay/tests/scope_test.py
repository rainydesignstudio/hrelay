"""Phase I only. All principals and decisions below are synthetic."""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PKG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PKG / "scripts"))
import scope_check as scope
from relay_core import RelayError

NOW = 1830297600
PARTIES = dict(sender="codex:11111111-1111-1111-1111-111111111111",
               recipient="ag:22222222-2222-2222-2222-222222222222",
               business_workspace="demo", object="doc-7", base_revision="v6")


def sample():
    return dict(request=dict(PARTIES, actions=[dict(id="op1", action="edit")]),
                grant=dict(PARTIES, ref="decision-1", limits={"edit": 1},
                           expires=NOW + 30, revoked=False), history=[])


def simulate(data, *, now=NOW, fresh=True):
    # Only this in-process fixture can supply an observed effective decision.
    report = scope._compare(data, now, simulated=True, fresh=fresh)
    assert report["mode"] == "simulation"
    return report


class Scope(unittest.TestCase):
    def setUp(self):
        self.d = sample()
        self.g = self.d["grant"]
        self.r = self.d["request"]

    def test_exact_match_never_grants_authority(self):
        with patch.object(scope.time, "time", return_value=NOW):
            got = scope.compare(self.d)
        self.assertEqual(got["mode"], "comparison")
        self.assertEqual(got["ref"], "decision-1")
        self.assertEqual(got["checked_at"], NOW)
        self.assertEqual(got["actions"][0]["scope"], "match")
        self.assertEqual(got["actions"][0]["next"], "verify_evidence")
        self.assertEqual(got["validity"], "unknown")
        self.assertEqual(got["handling"], "hold")
        self.assertIn("unverified_source", got["reasons"])
        trial = simulate(self.d)
        self.assertEqual(trial["validity"], "valid")
        self.assertEqual(trial["handling"], "check_host")

    def test_no_original_and_incomplete_grant(self):
        for key in ("expires", "ref", "revoked"):
            d = sample()
            del d["grant"][key]
            got = simulate(d)
            self.assertIn(key, got["reasons"])
            self.assertEqual(got["validity"], "unknown")
        del self.d["grant"]
        self.assertEqual(simulate(self.d)["actions"][0]["scope"], "missing")

    def test_no_trust_in_supplied_role_or_attestation(self):
        for field in ("role", "source", "valid", "fresh", "verified", "approved",
                      "trusted", "token", "simulated", "origin", "proof", "text"):
            for obj in (self.d, self.g, self.r, self.r["actions"][0]):
                with self.subTest(field=field):
                    obj[field] = "user"
                    with self.assertRaises(RelayError):
                        scope.compare(self.d)
                    del obj[field]

    def test_bound_principals_and_business_object(self):
        for key, wrong in dict(sender=PARTIES["sender"].replace("1", "3"),
                               recipient="dsh:session-"+PARTIES["recipient"][3:],
                               business_workspace="elsewhere", object="doc-8",
                               base_revision="v7").items():
            d = sample()
            d["request"][key] = wrong
            self.assertIn(key, simulate(d)["actions"][0]["outside"])
            del d["request"][key]
            self.assertIn(key, simulate(d)["actions"][0]["missing"])
        self.r["recipient"] = self.g["recipient"] = self.g["sender"]
        self.assertIn("same_endpoint", simulate(self.d)["actions"][0]["outside"])

    def test_reply_is_independent_of_edit(self):
        self.r["actions"] += [dict(id="op2", action="reply"), dict(id="op3", action="push")]
        got = simulate(self.d)
        self.assertEqual([r["scope"] for r in got["actions"]], ["match", "outside", "outside"])
        self.assertEqual(got["handling"], "hold")
        self.g["limits"]["reply"] = 1
        self.assertEqual(simulate(self.d)["actions"][1]["scope"], "match")

    def test_report_only_then_new_grant_uses_business_history(self):
        # The simulation has a fresh decision. User-provided JSON alone never does.
        self.r["actions"].append(dict(id="r1", action="reply"))
        self.g["limits"] = {"reply": 1}
        got = simulate(self.d)
        self.assertEqual([a["next"] for a in got["actions"]], ["review_scope", "check_host"])
        self.assertEqual(scope.compare(self.d)["actions"][1]["next"], "verify_evidence")
        self.d["checkpoint"] = "after_approval"
        self.assertEqual(simulate(self.d, fresh=False)["handling"], "hold")
        self.assertEqual(simulate(self.d, now=NOW + 30)["actions"][1]["next"], "stop")
        self.g["revoked"] = True
        self.assertEqual(simulate(self.d)["actions"][1]["next"], "stop")
        self.d["checkpoint"] = "reconnect"
        self.d["grant"] = dict(self.g, ref="decision-2", revoked=False, limits={"edit": 2})
        for state in ("unknown", "pending", "done"):
            self.d["history"] = [dict(id="op1", action="edit", state=state)]
            result = simulate(self.d)
            self.assertEqual([a["next"] for a in result["actions"]], ["reconcile", "review_scope"])
        self.assertEqual(simulate(self.d)["handling"], "reconcile_first")

    def test_batch_capacity_and_exhaustion(self):
        self.r["actions"].append(dict(id="op2", action="edit"))
        self.assertTrue(all("count" in r["outside"] for r in simulate(self.d)["actions"]))
        self.g["limits"]["edit"] = 2
        self.assertEqual(simulate(self.d)["handling"], "check_host")
        self.d["history"].append(dict(id="old", action="edit", state="done"))
        self.assertTrue(all("count" in r["outside"] for r in simulate(self.d)["actions"]))
        self.g["limits"]["edit"] = 0
        self.assertEqual(simulate(self.d)["actions"][0]["scope"], "outside")

    def test_history_omission_distinct_from_empty_ledger(self):
        del self.d["history"]
        self.assertIn("history", simulate(self.d)["actions"][0]["missing"])

    def test_replay_and_conflicting_id_do_not_start_another_operation(self):
        self.g["limits"]["edit"] = 2
        for action, reason in (("edit", "replay"), ("reply", "id_conflict")):
            self.d["history"] = [dict(id="op1", action=action, state="done")]
            got = simulate(self.d)
            self.assertIn(reason, got["actions"][0]["outside"])
            self.assertEqual(got["handling"], "reconcile_first")

    def test_unknown_save_blocks_a_new_number(self):
        for state in ("pending", "unknown"):
            self.d["history"] = [dict(id="original", action="edit", state=state)]
            got = simulate(self.d)
            self.assertEqual(got["actions"][0]["next"], "reconcile")
            self.assertIn("unsettled", got["actions"][0]["missing"])
            self.g["revoked"] = True
            got = simulate(self.d)
            self.assertEqual(got["handling"], "stop_cancel_pending")
            self.assertEqual(got["actions"][0]["next"], "reconcile")
            self.g["revoked"] = False

    def test_expiry_inclusive_and_stale_observation(self):
        self.assertEqual(simulate(self.d, now=NOW + 29)["validity"], "valid")
        got = simulate(self.d, now=NOW + 30)
        self.assertEqual(got["validity"], "invalid")
        self.assertIn("expired", got["reasons"])
        self.assertEqual(simulate(self.d, fresh=False)["validity"], "unknown")

    def test_recheck_each_boundary_no_cached_permission(self):
        for stage in ("after_approval", "reconnect", "handoff"):
            d = sample()
            self.assertEqual(simulate(d)["handling"], "check_host")
            d["checkpoint"] = stage
            self.assertEqual(simulate(d, fresh=False)["handling"], "hold")
            d["grant"]["revoked"] = True
            got = simulate(d)
            self.assertEqual(got["handling"], "stop_cancel_pending")
            self.assertEqual(got["actions"][0]["next"], "stop")

    def test_disconnection_takeover_and_instant_approval(self):
        for stage, step in (("disconnected", "hold"), ("takeover", "stop_cancel_pending"),
                            ("approval_executes", "no_final_check")):
            got = simulate(dict(self.d, checkpoint=stage))
            self.assertEqual(got["handling"], step)
            self.assertNotEqual(got["actions"][0]["next"], "check_host")

    def test_invalid_input_rejected_without_echo(self):
        for key, bad in (("ref", "../../secret"), ("expires", True), ("revoked", "false"),
                         ("limits", {"edit": -1}), ("limits", {"edit": True}),
                         ("limits", {"edit": 1.5}), ("sender", "ag:@demo"),
                         ("object", "https://example.invalid")):
            d = sample()
            d["grant"][key] = bad
            with self.assertRaises(RelayError):
                scope.compare(d)
        for raw in (b'{"k":1,"k":2}', b'{"k":NaN}', b'{"x":{"x":1,"x":2}}', b'\xff',
                    b'[' * 2000, b'0' * (scope.MAX_INPUT + 1)):
            with self.assertRaises(RelayError):
                scope.read_input(io.BytesIO(raw))

    def test_duplicate_action_id(self):
        self.r["actions"] *= 2
        with self.assertRaises(RelayError):
            scope.compare(self.d)

    def test_only_the_new_action_needs_scope_review(self):
        self.r["actions"] += [dict(id="op2", action="margin")]
        first = simulate(self.d)
        self.assertEqual([row["next"] for row in first["actions"]], ["check_host", "review_scope"])
        self.g["limits"]["margin"] = 1
        self.assertEqual(simulate(self.d)["handling"], "check_host")
        self.assertEqual(scope.compare(self.d)["handling"], "hold")

    def test_after_approval_time_is_sampled_again(self):
        with patch.object(scope.time, "time", side_effect=[NOW, NOW + 30]):
            first = scope.compare(self.d)
            self.d["checkpoint"] = "after_approval"
            last = scope.compare(self.d)
        self.assertEqual(first["validity"], "unknown")
        self.assertEqual(last["handling"], "stop_cancel_pending")
        self.assertEqual(last["checked_at"], NOW + 30)

    def test_unknown_history_cannot_be_erased_by_renaming_an_action(self):
        self.d["history"] = [dict(id="op1", action="edit", state="pending")]
        self.r["actions"] = [dict(id="op1", action="reply")]
        self.g["limits"]["reply"] = 1
        got = simulate(self.d)["actions"][0]
        self.assertEqual(got["outside"], ["id_conflict"])
        self.assertEqual(got["next"], "reconcile")

    def test_shell_chain_cannot_mistake_report_for_approval(self):
        with tempfile.TemporaryDirectory() as home:
            cmd = ['sh', '-c', '"$@" && echo SHOULD_NOT_RUN', 'check', sys.executable,
                   '-IB', str(PKG/'scripts/hrelay.py'), 'check-scope', '--json']
            got = subprocess.run(cmd, input=json.dumps(self.d).encode(), capture_output=True,
                                 env=dict(HOME=home, PATH='/bin:/usr/bin'), timeout=5)
            self.assertEqual(got.returncode, 3)
            self.assertNotIn(b'SHOULD_NOT_RUN', got.stdout)
            self.assertEqual(json.loads(got.stdout)["validity"], "unknown")

    def test_cli_json_and_text_are_offline_and_do_not_use_state(self):
        with tempfile.TemporaryDirectory() as td:
            env = dict(HOME=td, PATH="/nonexistent", LANG="en_US.UTF-8", DSH_SESSION_ID="discard")
            cmd = [sys.executable, "-IB", str(PKG/"scripts/hrelay.py"),
                   "--state-dir", str(Path(td)/"no-state"), "check-scope"]
            for suffix in ([], ["--json"]):
                got = subprocess.run(cmd+suffix, env=env, input=json.dumps(self.d).encode(),
                                     timeout=5, capture_output=True)
                self.assertEqual(got.returncode, 3, got.stderr)
                if suffix:
                    self.assertEqual(json.loads(got.stdout)["mode"], "comparison")
                else:
                    self.assertIn(b"Scope only", got.stdout)
                self.assertNotIn(PARTIES["recipient"].encode(), got.stdout)
            bad = subprocess.run(cmd+["--json"], env=env, input=b'{"token":"NEVER-ECHO"}',
                                 capture_output=True, timeout=5)
            self.assertEqual(bad.returncode, 1)
            self.assertNotIn(b"NEVER-ECHO", bad.stdout + bad.stderr)
            self.assertNotIn(b"Traceback", bad.stderr)
            self.assertEqual(list(Path(td).iterdir()), [])

    def test_runtime_never_dispatches_or_opens_state(self):
        import hrelay
        before = deepcopy(self.d)
        data = json.dumps(self.d).encode()
        with patch.object(hrelay, "connect", side_effect=AssertionError), \
             patch.object(hrelay, "rpc", side_effect=AssertionError), \
             patch.object(hrelay, "send", side_effect=AssertionError), \
             patch.object(hrelay, "current", side_effect=AssertionError), \
             patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(data))), \
             patch.object(sys, "argv", ["hrelay", "check-scope", "--json"]), \
             patch.object(sys, "stdout", new_callable=io.StringIO) as out:
            with self.assertRaises(SystemExit) as rc:
                hrelay.main()
            self.assertEqual(rc.exception.code, 3)
            self.assertEqual(json.loads(out.getvalue())["handling"], "hold")
        self.assertEqual(self.d, before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
