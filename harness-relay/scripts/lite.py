"""One short exchange, owned by the existing AG receiver. No message store."""
from dataclasses import dataclass
import hashlib
import json
import re
import secrets
import sys
import threading
import time

import links
import local_platform as local
import modes
import relations
import relay_core as core
from relay_core import RelayError, require

TTL = 48 * 3600
PREFIX = "lite."
ID = re.compile(r"lite\.[0-9a-f]{32}\.[0-9a-f]{24}")
REF = re.compile(r"[0-9a-f]{32}")


def route(actor, target):
    pair = links.pair(actor, target)
    require({x.partition(":")[0] for x in pair} == {"codex", "ag"} and
            (not local.SELECTED_HOSTS or {"codex","ag"} <= local.SELECTED_HOSTS),
            "Lite needs Codex and Antigravity on this installation")


def failure(message="Lite reference invalid or expired"):
    raise RelayError(message, code="LITE_UNAVAILABLE")


def request(args, actor, target=None, alias=None):
    """No fallback to durable send/reply. Only receiver-issued IDs can be reused."""
    reply = args.mode == "reply"
    mid = args.target if reply else args.id
    if args.state_dir or args.handoff is not None or (reply and args.id):
        failure("no Lite handoff, separate profile or custom reply ID")
    ref = getattr(args, "reply_ref", None)
    if reply and not REF.fullmatch(ref or ""):
        failure("supply --reply-ref from the original Lite envelope")
    if mid is not None and not ID.fullmatch(mid):
        failure("use only a receiver-issued Lite ID")
    if not reply:
        route(actor, target)
        stamp = links.ticket(core.STATE, actor, target, alias=alias)
        profile = relations.load(core.STATE)["instance"]
    status = core.rpc(op="status")
    if not (status.get("lite")==1 and status.get("version")==core.VERSION and
            status.get("link")==links.PROTOCOL and status.get("agentapi") and status.get("instance")):
        failure("no compatible Lite receiver")
    instance = status["instance"]
    if mid and not mid.startswith(PREFIX + instance + "."):
        failure()
    body = args.text if args.text != "-" else sys.stdin.read(core.MAX+1)
    core.check_text(body)
    base = dict(instance=instance, version=core.VERSION, link=links.PROTOCOL, actor=actor)
    if not reply:
        preview = core.rpc(op="lite-prepare", **base, target=target, alias=alias, profile=profile,
                           stamp=list(stamp), text=body, mid=mid)
        require(preview.get("state")=="dry-run" and preview.get("sender")==actor
                and preview.get("target")==target and ID.fullmatch(preview.get("id") or "")
                and preview["id"].startswith(PREFIX+instance+".")
                and (not mid or preview["id"]==mid), "wrong Lite reservation")
        mid = preview["id"]
        if args.dry_run:
            return preview
    try:
        out = core.rpc(op="lite-reply" if reply else "lite-send", **base, mid=mid, text=body,
                       ref=ref, dry=args.dry_run)
        require(out.get("sender")==actor and out.get("mode")=="lite"
                and out.get("reply_to")== (mid if reply else None)
                and ID.fullmatch(out.get("id") or "") and out["id"].startswith(PREFIX+instance+".")
                and (reply or (out["target"]==target and out["id"]==mid)),
                "wrong Lite result")
        route(actor, out["target"])
        require(out["state"]==("dry-run" if args.dry_run else
                               "queued" if out["target"].startswith("codex:") else "accepted"),
                "uncertain Lite result")
        return out
    except (OSError,ValueError,KeyError,TypeError,RelayError,EOFError,KeyboardInterrupt) as exc:
        if isinstance(exc, RelayError) and exc.code in ("LITE_UNAVAILABLE","LINK_CHANGED","LINK_PAUSED",
                                                         "LINK_REQUIRED","DUPLICATE_ID","MODE_INVALID"):
            raise
        if args.dry_run:
            failure()
        raise RelayError("Lite delivery uncertain; do not resend", code="LITE_UNCERTAIN", mid=mid) from exc


@dataclass
class Entry:
    sender: str
    target: str
    alias: str | None
    profile: str
    stamp: tuple
    fingerprint: bytes
    reference: str
    rid: str
    until: float
    wall_until: float
    phase: str = "reserved"


class Window:
    """Instance and caller are scoped to the same trusted account as the CLI."""
    def __init__(self, instance, *, limit=4096, tick=time.monotonic, wall=time.time, schedule=True):
        self.instance = instance
        self.limit = limit
        self.tick, self.wall = tick, wall
        self.last = tick(), wall()
        self.entries = {}
        self.lock = threading.Lock()
        self.timer = None
        self.schedule = schedule

    def _id(self):
        return PREFIX+self.instance+"."+secrets.token_hex(12)

    def _sweep(self):
        now, wall = self.tick(), self.wall()
        if now < self.last[0] or wall < self.last[1]:
            self.entries.clear()
        self.last = now, wall
        for mid, row in list(self.entries.items()):
            if now >= row.until or wall >= row.wall_until:
                del self.entries[mid]
        return now, wall

    def _arm(self):
        # One timer per receiver, only while entries exist. Claims always check both clocks.
        if self.schedule and self.entries and self.timer is None:
            due = min(row.until for row in self.entries.values())
            self.timer = threading.Timer(max(.01, min(60, due-self.tick())), self.expire)
            self.timer.daemon = True
            self.timer.start()

    def expire(self):
        with self.lock:
            self.timer = None
            self._sweep()
            self._arm()

    def handle(self, root, req, deliver):
        op, actor, body = req["op"], modes.address(req["actor"]), req["text"]
        core.check_text(body)
        reply = op == "lite-reply"
        prepare = op == "lite-prepare"
        require(req["instance"] == self.instance and (prepare or reply or op == "lite-send"),
                "wrong receiver")
        mid = req.get("mid")
        if not (prepare and mid is None) and not (isinstance(mid,str) and ID.fullmatch(mid)):
            failure()
        digest = hashlib.sha256(body.encode()).digest()
        with self.lock, modes.locked(root):
            now, wall = self._sweep()
            profile = relations.load(root)["instance"]
            if reply:
                modes.load(root)
            elif modes.effective(root,actor) != "lite":
                failure("sender mode changed")
            if prepare:
                target = modes.address(req["target"])
                route(actor,target)
                alias = req["alias"]
                stamp = links.ticket(root,actor,target,alias=alias)
                if list(stamp)!=req["stamp"] or profile!=req["profile"]:
                    raise RelayError("Link changed",code="LINK_CHANGED")
                if mid is None:
                    if len(self.entries) >= self.limit:
                        failure("Lite window full")
                    mid = self._id()
                    require(mid not in self.entries, "ID collision")
                    self.entries[mid] = Entry(actor,target,alias,profile,stamp,digest,
                                              secrets.token_hex(16),self._id(),now+TTL,wall+TTL)
                    self._arm()
            row = self.entries.get(mid)
            if not row or row.profile != profile:
                failure()
            src,dst = (row.target,row.sender) if reply else (row.sender,row.target)
            route(src,dst)
            if actor!=src or (reply and req.get("ref")!=row.reference):
                failure()
            if not reply and (digest!=row.fingerprint or (prepare and (target,alias)!=(dst,row.alias))):
                failure("request changed")
            if links.ticket(root,src,dst,alias=None if reply else row.alias)!=row.stamp:
                raise RelayError("Link changed",code="LINK_CHANGED")
            if row.phase != ("awaiting_reply" if reply else "reserved"):
                if row.phase=="unknown":
                    raise RelayError("Lite result unknown; do not resend",code="LITE_UNCERTAIN",mid=mid)
                raise RelayError("Lite attempt already claimed or unavailable",code="DUPLICATE_ID")
            actual = row.rid if reply else mid
            result = dict(mode="lite",id=actual,sender=src,target=dst,reply_to=mid if reply else None)
            if prepare or req.get("dry"):
                return dict(result,state="dry-run")
            # Preserve the non-grant header. The typed namespace prevents durable-ID fallback.
            header, _ = core.envelope(tuple(src.split(":")),tuple(dst.split(":")),
                                      actual.split(".")[-1],body).split("\n",1)
            fields = dict(mode="lite",id=actual,sender=src,recipient=dst,text=body)
            if reply:
                fields["reply_to"] = mid
            else:
                fields["reply_ref"] = row.reference
            packet = header+"\n"+json.dumps(fields,ensure_ascii=False)
            self._sweep()
            if self.entries.get(mid) is not row:
                failure()
            row.phase = "claimed"
        try:
            deliver(dst,packet)
        except Exception as exc:
            with self.lock:
                row.phase = "unknown"
            raise RelayError("Lite result unknown; do not resend",code="LITE_UNCERTAIN",mid=mid) from exc
        with self.lock:
            row.phase = "complete" if reply else "awaiting_reply"
        return dict(result,state="queued" if dst.startswith("codex:") else "accepted")
