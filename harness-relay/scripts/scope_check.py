"""Read-only scope comparison. No dispatch, evidence lookup or persistence."""
from collections import Counter
import json
import re
import time

from relay_core import RelayError, require, valid_for

MAX_INPUT = 65536
BINDING = ("sender", "recipient", "business_workspace", "object", "base_revision")
CHECKPOINTS = ("initial", "after_approval", "reconnect", "handoff", "disconnected",
               "takeover", "approval_executes")
LABEL = re.compile(r"[\w][\w.:-]{0,95}")
REF = re.compile(r"[\w./:@#~-]{1,384}")
LIMIT = 2**53 - 1


def _unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "duplicate field")
    return data


def _object(value, keys):
    require(type(value) is dict and value.keys() <= set(keys), "unexpected fields or type")


def _label(value):
    require(isinstance(value, str) and LABEL.fullmatch(value), "invalid action or ID")


def _binding(obj):
    for key in BINDING:
        if key not in obj:
            continue
        value = obj[key]
        require(isinstance(value, str), "invalid binding")
        if key in ("sender", "recipient"):
            host, _, uid = value.partition(":")
            require(valid_for(host, uid), "expected a full host address")
        else:
            require(REF.fullmatch(value) and "://" not in value, "expected a short reference")


def _actions(rows, *, history=False):
    require(type(rows) is list and (history or rows), "expected action list")
    ids = set()
    for row in rows:
        _object(row, ("id", "action", "state") if history else ("id", "action"))
        _label(row.get("id"))
        _label(row.get("action"))
        require(row["id"] not in ids, "duplicate action ID")
        ids.add(row["id"])
        if history:
            require(row.get("state") in ("done", "pending", "unknown"), "invalid prior state")


def _validate(doc):
    _object(doc, ("request", "grant", "history", "checkpoint"))
    req = doc.get("request")
    _object(req, (*BINDING, "actions"))
    _binding(req)
    _actions(req.get("actions"))
    require(doc.get("checkpoint", "initial") in CHECKPOINTS, "invalid checkpoint")
    _actions(doc.get("history", []), history=True)
    grant = doc.get("grant", {})
    _object(grant, (*BINDING, "ref", "limits", "expires", "revoked"))
    _binding(grant)
    if "ref" in grant:
        _label(grant["ref"])  # An opaque local reference, never a path to follow.
    if "revoked" in grant:
        require(type(grant["revoked"]) is bool, "expected boolean revoked")
    if "expires" in grant:
        require(type(grant["expires"]) is int and 0 < grant["expires"] <= LIMIT,
                "expected positive Unix seconds")
    limits = grant.get("limits", {})
    require(type(limits) is dict, "invalid limits")
    for name, count in limits.items():
        _label(name)
        require(type(count) is int and 0 <= count <= LIMIT, "invalid action count")


def read_input(stream):
    raw = stream.read(MAX_INPUT + 1)
    require(0 < len(raw) <= MAX_INPUT, "expected 1..65536 bytes of JSON on stdin")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                          parse_constant=_invalid_number)
    except (ValueError, RecursionError):
        raise RelayError("invalid UTF-8 JSON") from None


def _invalid_number(_):
    raise RelayError("invalid JSON number")


def _compare(doc, now, *, simulated=False, fresh=False):
    """Only isolated tests supply simulated observations. Never read trust from JSON."""
    _validate(doc)
    req, grant = doc["request"], doc.get("grant", {})
    stage = doc.get("checkpoint", "initial")
    missing = [k for k in BINDING if k not in req or k not in grant]
    mismatch = [k for k in BINDING if k in req and k in grant and req[k] != grant[k]]
    if "sender" in req and req["sender"] == req.get("recipient"):
        mismatch.append("same_endpoint")
    if "limits" not in grant:
        missing.append("limits")
    if "history" not in doc:
        missing.append("history")
    gaps = [k for k in ("ref", "expires", "revoked") if k not in grant]
    if grant.get("revoked"):
        gaps.append("revoked_decision")
    if "expires" in grant and now >= grant["expires"]:
        gaps.append("expired")
    if not simulated or not fresh or stage == "disconnected":
        gaps.append("unverified_source")
    if "revoked_decision" in gaps or "expired" in gaps:
        validity = "invalid"
    elif gaps:
        validity = "unknown"
    else:
        validity = "valid"

    history = {h["id"]: h for h in doc.get("history", [])}
    used = Counter(h["action"] for h in history.values() if h["state"] == "done")
    pending = {h["action"] for h in history.values() if h["state"] != "done"}
    requested = Counter(row["action"] for row in req["actions"])
    results = []
    for row in req["actions"]:
        action, aid = row["action"], row["id"]
        outside, absent = list(mismatch), list(missing)
        if "limits" in grant:
            if action not in grant["limits"]:
                outside.append("action")
            elif used[action] + requested[action] > grant["limits"][action]:
                outside.append("count")
        previous = history.get(aid)
        if previous:
            outside.append("replay" if previous["action"] == action else "id_conflict")
        if action in pending:
            absent.append("unsettled")
        scope = "outside" if outside else "missing" if absent else "match"
        # A late stop never proves an already submitted operation did not run.
        if previous or action in pending or stage == "approval_executes":
            step = "reconcile"
        elif stage == "takeover" or validity == "invalid":
            step = "stop"
        elif outside:
            step = "review_scope"
        elif absent or validity == "unknown":
            step = "verify_evidence"
        else:
            step = "check_host"
        results.append(dict(id=aid, action=action, scope=scope, outside=outside,
                            missing=absent, next=step))
    if stage == "takeover" or validity == "invalid":
        handling = "stop_cancel_pending"
    elif stage == "approval_executes":
        handling = "no_final_check"
    elif any(row["next"] == "reconcile" for row in results):
        handling = "reconcile_first"
    elif any(row["next"] != "check_host" for row in results):
        handling = "hold"
    else:
        handling = "check_host"
    return dict(handling=handling, mode="simulation" if simulated else "comparison", checked_at=now,
                checkpoint=stage, ref=grant.get("ref"), validity=validity, reasons=gaps,
                actions=results)


def compare(doc):
    """User-supplied descriptions may narrow the result but never establish authority."""
    return _compare(doc, int(time.time()))


def render(report):
    guidance = {
        "verify_evidence": "补核依据 / Verify evidence",
        "review_scope": "核对差异 / Review scope",
        "reconcile": "查原结果，勿重试 / Reconcile before retry",
        "stop": "停止 / Stop",
        "check_host": "另核宿主条件 / Check host",
    }
    handling = {
        "hold": "暂停，补核缺口 / Hold for evidence",
        "stop_cancel_pending": "停止，尽量撤销排队项 / Stop and cancel where possible",
        "no_final_check": "批准后直接运行，先核在途 / Immediate execution, verify in-flight work",
        "reconcile_first": "先查原记录 / Reconcile first",
        "check_host": "另核宿主条件 / Check host",
    }
    lines = [f"范围比对 / Scope only | {report['checkpoint']} | Unix {report['checked_at']}",
             f"依据 / Ref: {report['ref'] or '-'}",
             f"效力 / Validity: {report['validity']} ({', '.join(report['reasons']) or '-'})"]
    for row in report["actions"]:
        why = row["outside"] + row["missing"]
        lines.append(f"{row['id']}  {row['action']}  {row['scope']}  "
                     f"{', '.join(why) or '-'}  -> {guidance[row['next']]}")
    lines.append(handling[report['handling']])
    lines.append("仅核对，不执行 / No action taken")
    return "\n".join(lines)
