"""Offline examples of an optional project convention. No adapter, scheduler, or I/O to hosts."""
from pathlib import Path
import json
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
VERSION = "native-status-v1"
PACKAGE = "case/p1"
SOURCE, TARGET = "source-08", "worker-080"
TASK = dict(task="DOC-5", object="row-2", base_revision="v1", action="edit-42")
ROUTES = {(SOURCE, TARGET), ("source-080", TARGET), (SOURCE, "worker-081")}


def assignment(round=1):
    return dict(TASK, package=PACKAGE, round=round, target=TARGET)


def mode(selected, versions):
    if not selected:
        return "manual"
    return VERSION if versions and all(v == VERSION for v in versions) else "review"


class Desk:
    """Fixture with one owner of the synthetic project record. No free-text parsing."""
    def __init__(self):
        self.messages = {}
        self.rounds = {}
        self.actions = {}
        self.sends = 0

    def offer(self, key, request, *, role="assistant", section="assignment", fresh=True,
              allowed=True, candidates=(TARGET,), selected=True, versions=(VERSION,)):
        # key and provenance come from a trusted fixture, never from the message body.
        if not (allowed and fresh and role == "assistant" and section == "assignment"):
            return "ignore"
        src, mid = key
        if not mid or set(request) != set(assignment()) or type(request["round"]) is not int:
            return "review"
        dst = request["target"]
        if (any(request[k] != v for k, v in TASK.items()) or request["round"] < 1
                or not isinstance(dst, str) or (src, dst) not in ROUTES
                or candidates != (dst,) or request["package"] != PACKAGE
                or mode(selected, versions) == "review"):
            return "review"
        batch = (src, dst, request["task"], request["round"])
        if key in self.messages:
            return "reconcile" if self.messages[key] == request else "review"
        if batch in self.rounds:
            return "reconcile"
        self.messages[key] = request.copy()
        self.rounds[batch] = "delivery_unknown"
        self.sends += 1
        return "reserved"

    def confirm(self, key, turn, readback):
        request = self.messages[key]
        target = request["target"]
        if turn and readback == (target, turn, key):
            batch = (key[0], target, request["task"], request["round"])
            self.rounds[batch] = turn
            return turn
        return "delivery_unknown"

    def begin(self, key, *, permitted):
        req = self.messages[key]
        batch = (key[0], req["target"], req["task"], req["round"])
        if not permitted or self.rounds[batch] == "delivery_unknown":
            return "hold"
        # Project is fixed. This action ID survives a new round, worker or source.
        operation = (req["object"], req["base_revision"], req["action"])
        if operation in self.actions:
            return "reconcile"
        self.actions[operation] = "pending"
        return "start"


class Assignment(unittest.TestCase):
    def test_only_fresh_designated_assignments(self):
        d, key = Desk(), (SOURCE, "msg-1")
        for role in ("user", "tool", "system"):
            self.assertEqual(d.offer(key, assignment(), role=role), "ignore")
        for channel in ("chat", "quote", "example", "attachment", "notification", "reply"):
            self.assertEqual(d.offer(key, assignment(), section=channel), "ignore")
        for option in (dict(fresh=False), dict(allowed=False)):
            self.assertEqual(d.offer(key, assignment(), **option), "ignore")
        for matches in ((), ("worker-08",), (TARGET, TARGET)):
            self.assertEqual(d.offer(key, assignment(), candidates=matches), "review")
        for field in assignment():
            request = assignment()
            del request[field]
            self.assertEqual(d.offer(key, request), "review")
        for field, value in (("round", True), ("round", 0), ("task", "DOC-"),
                             ("action", "edit-420"), ("object", "row-1"), ("base_revision", "v2")):
            self.assertEqual(d.offer(key, dict(assignment(), **{field: value})), "review")
        self.assertEqual(d.offer(("other", "msg-1"), assignment()), "review")
        self.assertEqual(d.offer((SOURCE, ""), assignment()), "review")
        self.assertEqual(d.sends, 0)

    def test_opt_in_only(self):
        self.assertEqual(mode(False, ()), "manual")
        self.assertEqual(Desk().offer((SOURCE, "x"), assignment(), selected=False, versions=()), "reserved")
        for versions in ((), ("v2",), (VERSION, "v2"), ("", VERSION)):
            d = Desk()
            self.assertEqual(d.offer((SOURCE, "x"), assignment(), versions=versions), "review")
            self.assertEqual(d.sends, 0)

    def test_unknown_then_reconcile_by_native_ids(self):
        d, key = Desk(), (SOURCE, "m01")
        self.assertEqual(d.offer(key, assignment()), "reserved")
        for turn, evidence in (("", None), ("t", None), ("t", ("worker-081", "t", key)),
                               ("t", (TARGET, "t", (SOURCE, "m010")))):
            self.assertEqual(d.confirm(key, turn, evidence), "delivery_unknown")
            self.assertEqual(d.offer(key, assignment()), "reconcile")
            self.assertEqual(d.begin(key, permitted=True), "hold")
        self.assertEqual(d.offer(key, assignment(2)), "review")
        self.assertEqual(d.confirm(key, "t", (TARGET, "t", key)), "t")
        self.assertEqual(d.begin(key, permitted=False), "hold")
        self.assertEqual(d.begin(key, permitted=True), "start")
        self.assertEqual(d.begin(key, permitted=True), "reconcile")
        self.assertEqual(d.sends, 1)

    def test_distinct_sources_targets_and_stable_action(self):
        d = Desk()
        for i, (key, dst) in enumerate([((SOURCE, "m01"), TARGET),
                                       (("source-080", "m01"), TARGET),
                                       ((SOURCE, "m010"), "worker-081")]):
            self.assertEqual(d.offer(key, dict(assignment(), target=dst), candidates=(dst,)), "reserved")
            d.confirm(key, str(i), (dst, str(i), key))
            self.assertEqual(d.begin(key, permitted=True), "reconcile" if i else "start")
        self.assertEqual(d.offer((SOURCE, "copy"), assignment()), "reconcile")
        self.assertEqual((d.sends, len(d.actions)), (3, 1))


NEXT = {
    "received": ("in_progress", "blocked", "ready_for_review"),
    "in_progress": ("blocked", "ready_for_review"),
    "blocked": ("in_progress", "ready_for_review"),
    "ready_for_review": (),
}


def example(name="README.md"):
    text = (ROOT / name).read_text(encoding="utf-8")
    return json.loads(text.split("<!-- native-example -->\n```json\n")[1].split("\n```")[0])


def allowed(previous, item, resolved=False):
    code = item.get("result")
    if not isinstance(code, str) or code not in NEXT:
        return False
    if code in ("blocked", "ready_for_review"):
        key = "blocker" if code == "blocked" else "evidence"
        who = item.get("next")
        if not item.get(key) or not isinstance(who, dict) or not who.get("actor") or not who.get("action"):
            return False
    if previous is None or previous == code:
        return True
    return code in NEXT[previous] and (previous != "blocked" or resolved)


class Reports:
    """In-memory timeline for one verified assignment. Never executes work."""
    def __init__(self, mid):
        self.mid = mid
        self.originals = {}
        self.timeline = []
        self.review = []
        self.notifications = []
        self.reminders = True

    def record(self, item, *, actor=TARGET, version=VERSION, ordered=True, resolved=False):
        key = item.get("id")
        def hold(reason):
            self.review.append((item.copy(), reason))
            return "review"

        if actor != TARGET or item.get("reply_to") != self.mid or not key:
            return hold("identity")
        if any(row.get("id") == key for row, _ in self.review):
            return hold("disputed ID")
        if version != VERSION or not ordered:
            return hold("version or order")
        if key in self.originals:
            return "duplicate" if self.originals[key] == item else hold("conflict")
        kind = item.get("kind", "reply")
        ref = item.get("amends")
        trial = self.timeline.copy()
        if kind == "supplement":
            if ref not in self.originals or "result" in item or not item.get("evidence"):
                return hold("supplement")
        elif kind == "correction":
            pos = next((i for i, (v, _) in enumerate(trial) if v["id"] == ref), None)
            if pos is None:
                return hold("reference")
            trial[pos] = (item, resolved)
        elif kind == "reply" and not ref:
            trial.append((item, resolved))
        else:
            return hold("kind")
        previous = None
        for update, verified in trial:
            if not allowed(previous, update, verified):
                return hold("result or transition")
            previous = update["result"]
        self.originals[key] = item.copy()
        self.timeline = trial
        self.reminders = False
        # Native ID, clock time and explanation alone are not progress.
        delta = {k: item.get(k) for k in ("result", "blocker", "next", "evidence", "amends")}
        if self.notifications and delta == self.notifications[-1]:
            return "unchanged"
        self.notifications.append(delta)
        return "relay"


class ReturnPath(unittest.TestCase):
    def test_example_after_reauthorization(self):
        data = example()
        desk = Desk()
        for index, row in enumerate(data["rounds"], 1):
            req = {k: data[k] for k in assignment() if k != "round"}
            req["round"] = row["round"]
            key = (data["source"], row["message"])
            self.assertEqual(req, assignment(index))
            self.assertEqual(desk.offer(key, req, versions=[data["version"]]), "reserved")
            turn = row["turn"]
            self.assertEqual(desk.confirm(key, turn, (TARGET, turn, key)), turn)
            feed = Reports(key[1])
            self.assertTrue(feed.reminders)
            self.assertEqual(desk.begin(key, permitted=False), "hold")
            self.assertEqual(len(desk.actions), 0)
            for receipt in row["reports"]:
                if receipt["result"] == "in_progress":
                    # The second grant came from outside the report stream.
                    self.assertEqual(index, 2)
                    self.assertEqual(desk.begin(key, permitted=True), "start")
                if receipt["result"] == "ready_for_review":
                    self.assertEqual(list(desk.actions.values()), ["pending"])
                    desk.actions[next(iter(desk.actions))] = "done"
                self.assertEqual(feed.record(receipt, actor=data["target"]), "relay")
                self.assertFalse(feed.reminders)
                self.assertEqual(feed.record(receipt), "duplicate")
            if index == 1:
                self.assertEqual(feed.timeline[-1][0]["result"], "blocked")
            else:
                self.assertEqual(desk.begin(key, permitted=True), "reconcile")
                self.assertEqual(feed.timeline[-1][0]["result"], "ready_for_review")
        self.assertEqual((desk.sends, len(desk.actions)), (2, 1))

    def test_return_is_not_acceptance(self):
        report = example()["rounds"][1]["reports"][-1]
        feed = Reports("m-10")
        self.assertEqual(feed.record(report), "relay")
        self.assertFalse(feed.reminders)
        self.assertEqual(feed.record(dict(report, id="different")), "unchanged")
        self.assertEqual(feed.record(dict(report, id="more", evidence="run/2#hash")), "relay")
        self.assertEqual(len(feed.notifications), 2)
        self.assertEqual(feed.timeline[-1][0]["result"], "ready_for_review")

    def test_wrong_executor_parent_or_round(self):
        feed = Reports("m-10")
        r = example()["rounds"][1]["reports"][0]
        self.assertEqual(feed.record(r, actor="worker-081"), "review")
        self.assertEqual(feed.record(dict(r, reply_to="m-1")), "review")
        self.assertEqual(feed.record(r, ordered=False), "review")
        self.assertTrue(feed.reminders)
        self.assertFalse(feed.notifications)


class Anomalies(unittest.TestCase):
    def setUp(self):
        self.feed = Reports("m-10")
        self.received, self.progress, self.ready = example()["rounds"][1]["reports"]
        self.block = dict(example()["rounds"][0]["reports"][0], reply_to="m-10")

    def test_exact_status_and_version_only(self):
        f = self.feed
        codes = ("accepted", "running", "IN_PROGRESS", "in-progress", "in progress",
                 "in_progress ", "finished", "unknown", "", None, True, [])
        versions = ("", "native-status-v2", None)
        for n, code in enumerate(codes):
            self.assertEqual(f.record(dict(self.progress, id=f"c{n}", result=code)), "review")
        for n, version in enumerate(versions):
            self.assertEqual(f.record(dict(self.received, id=f"v{n}"), version=version), "review")
        for source, key in ((self.block, "next"), (self.block, "blocker"),
                            (self.ready, "next"), (self.ready, "evidence"), (self.progress, "result")):
            item = {k: v for k, v in source.items() if k != key}
            self.assertEqual(f.record(dict(item, id=source["id"] + key)), "review")
        self.assertEqual([reason for _, reason in f.review].count("version or order"), len(versions))
        self.assertEqual(len(f.review), len(codes) + len(versions) + 5)
        self.assertEqual(f.record(dict(self.progress, id="c0")), "review")
        self.assertTrue(f.reminders)
        self.assertFalse(f.timeline or f.notifications)

    def test_block_requires_resolution(self):
        f = self.feed
        self.assertEqual(f.record(self.block), "relay")
        self.assertFalse(f.reminders)
        for r in (self.received, self.progress, self.ready):
            self.assertEqual(f.record(r), "review")
        self.assertEqual(f.timeline[-1][0], self.block)
        self.assertEqual(f.record(dict(self.progress, id="cleared"), resolved=True), "relay")
        self.assertEqual(f.record(dict(self.block, id="again")), "relay")
        self.assertEqual(f.record(dict(self.ready, id="final"), resolved=True), "relay")
        self.assertEqual(f.record(dict(self.progress, id="late")), "review")
        self.assertEqual(len(f.notifications), 4)

    def test_duplicate_conflict_and_repair(self):
        f = self.feed
        for r in (self.received, self.progress, self.ready):
            self.assertEqual(f.record(r), "relay")
        self.assertEqual(f.record(dict(self.progress, result="received")), "review")
        self.assertEqual(f.record(dict(self.progress, id="r-00"), ordered=False), "review")
        self.assertEqual(f.record(dict(self.ready, id="r-5", kind="correction", amends="other")), "review")
        # Replacing the middle entry must also preserve its successor's validity.
        bad = dict(self.block, id="bad", kind="correction", amends="r-3")
        self.assertEqual(f.record(bad), "review")
        self.assertEqual(f.timeline[1][0], self.progress)
        fixed = dict(self.ready, id="fix", evidence="run/2#correct", kind="correction", amends="r-4")
        self.assertEqual(f.record(fixed), "relay")
        self.assertEqual(f.record(fixed), "duplicate")
        self.assertEqual(f.record(dict(fixed, id="rival")), "review")
        supplement = dict(id="extra", reply_to="m-10", kind="supplement", amends="fix", evidence="run/2#hash")
        self.assertEqual(f.record(dict(supplement, id="bad-extra", result="received")), "review")
        self.assertEqual(f.record(supplement), "relay")
        self.assertEqual(f.timeline[-1][0], fixed)
        self.assertEqual(f.originals["r-4"], self.ready)
        self.assertEqual(len(f.notifications), 5)


class Watch:
    """Virtual minutes, one native route. Only an explicit resume resets a sleeping observer."""
    def __init__(self):
        self.since = self.reads = 0
        self.awake = True
        self.seen = set()
        self.returned = []
        self.processed = set()
        self.accepted = False

    def tick(self, minute, *, source=None, echo=False, ok=True, known=True, pending=()):
        if not self.awake:
            return "asleep"
        self.reads += 1
        if not ok or not known:
            return "review"
        fresh = source and not echo and source not in self.seen
        if fresh:
            self.since = minute
            self.seen.add(source)
        before = len(self.returned)
        for key in pending:
            if key not in self.returned:
                self.returned.append(key)
        if not fresh and len(self.returned) == before and minute - self.since >= 30:
            self.awake = False
        return "checked"

    def resume(self, minute, *, explicit=False):
        if explicit and not self.awake:
            self.awake = True
            self.since = minute


def sleep_demo(direct):
    w = Watch()
    w.tick(0, source=("m-10", 1), pending=("r-2",))
    for t in range(1, 31):
        w.tick(t, source=("m-10", 1), pending=("r-2", "r-3"))
    assert not w.awake and w.returned == ["r-2", "r-3"]
    # The still-authorized worker saves its result while the observer sleeps.
    saved = ("r-4", "run/2#diff")
    if direct:
        w.returned.append(saved[0])
    w.resume(39)
    assert w.tick(39, pending=(saved[0],)) == "asleep"
    assert (saved[0] in w.returned) == direct
    w.resume(40, explicit=True)
    for t in (40, 41):
        w.tick(t, pending=("r-2", "r-3", saved[0]))
    assert not w.processed and saved[0] in w.returned
    w.processed.add(saved[0])
    return w


class Recovery(unittest.TestCase):
    def test_quiet_clock_and_read_failure(self):
        w = Watch()
        w.tick(0, source=("m-1", 1))
        w.tick(20, source=("m-1", 2))
        w.tick(30, source=("m-1", 2))
        w.tick(45, source=("relay", 1), echo=True)
        self.assertEqual(w.since, 20)
        self.assertEqual(w.tick(50, ok=False), "review")
        self.assertEqual(w.tick(51, known=False), "review")
        self.assertTrue(w.awake)
        w.tick(52, pending=("progress",))
        self.assertTrue(w.awake)
        w.tick(53, pending=("progress",))
        self.assertFalse(w.awake)
        self.assertEqual((w.since, w.reads, w.returned), (20, 8, ["progress"]))

    def test_sleep_with_direct_or_deferred_delivery(self):
        for direct in (True, False):
            w = sleep_demo(direct)
            self.assertEqual(w.reads, 33)
            self.assertEqual(w.returned, ["r-2", "r-3", "r-4"])
            self.assertEqual(w.processed, {"r-4"})
            self.assertFalse(w.accepted)

    def test_restart_and_stop_preserve_pending_operation(self):
        d, key = Desk(), (SOURCE, "m-1")
        d.offer(key, assignment())
        d.confirm(key, "t-1", (TARGET, "t-1", key))
        self.assertEqual(d.begin(key, permitted=True), "start")
        # Recover from the project record instead of a conversation's memory.
        other = Desk()
        other.messages = d.messages.copy()
        other.rounds = d.rounds.copy()
        other.actions = d.actions.copy()
        self.assertEqual(other.offer(key, assignment()), "reconcile")
        self.assertEqual(other.begin(key, permitted=False), "hold")
        self.assertEqual(other.begin(key, permitted=True), "reconcile")
        self.assertEqual((other.sends, len(other.actions)), (0, 1))


class Guides(unittest.TestCase):
    def test_two_languages_one_example_and_code_table(self):
        sample = example()
        self.assertEqual([r["round"] for r in sample["rounds"]], [1, 2])
        self.assertEqual([[r["result"] for r in t["reports"]] for t in sample["rounds"]],
                         [["blocked"], ["received", "in_progress", "ready_for_review"]])
        for name in ("README.md", "README.en.md"):
            self.assertEqual(example(name), sample)
            guide = (ROOT / name).read_text(encoding="utf-8")
            body = guide.split("| result |", 1)[1].split("<!-- native-example -->", 1)[0]
            table = {}
            for code, rule, allowed_next in re.findall(r"^\| `(\w+)` \|([^|]+)\|([^|]+)\|$", body, re.M):
                self.assertNotIn(code, table)
                table[code] = tuple(re.findall(r"`(\w+)`", allowed_next))
                if code in ("blocked", "ready_for_review"):
                    self.assertIn("`next`", rule)
                    self.assertIn("`blocker`" if code == "blocked" else "`evidence`", rule)
            self.assertEqual(table, NEXT)

    def test_first_report_and_transition_matrix(self):
        items = {r["result"]: r for t in example()["rounds"] for r in t["reports"]}
        for code, item in items.items():
            feed = Reports(item["reply_to"])
            self.assertEqual(feed.record(item), "relay")
            self.assertFalse(feed.reminders)
            for target, candidate in items.items():
                self.assertEqual(allowed(code, candidate, True),
                                 code == target or target in NEXT[code])
                if code == "blocked" and code != target:
                    self.assertFalse(allowed(code, candidate))


if __name__ == "__main__":
    unittest.main(verbosity=2)
