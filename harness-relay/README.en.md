# Harness Relay 0.2.3.0

[中文](README.md) · [Agent instructions](SKILL.md)

For one trusted macOS account. Use Python 3.10 or later. The CLI and stdio server use the standard library. DSH wake and its tests need a runtime with node:sqlite. Examples include an optional `rtk proxy` prefix. Remove it if unavailable. Keep the extracted distribution as the maintenance tool.

Verify the 0.2.3.0 tag and published digest at [hrelay](https://github.com/rainydesignstudio/hrelay). Original hrelay material is under [MIT](LICENSE). Obtain hosts and external components under their own terms.

hrelay only delivers across different host types. Within one host, use native messaging even across workspaces. If unavailable, stop and report the gap. Do not relay through a third host. Across hosts, reuse the approved entry and routing store. Go to [daily messaging](#one-authorized-round-trip). In a new session check only relevant changes in identity, workspace, target and authority. Saved configuration does not guarantee a live receiver after restart.

## First setup and maintenance

Connect each required host and capability once per installation. Confirm that the host can find the matching guide and entry. Reuse a working installation without switching versions. After changes, verify only affected capabilities.

Use a trusted source for the archive digest. In an empty directory, verify the external checksum and extract the verified archive.

```sh
rtk proxy shasum -a 256 -c harness-relay-macos-0.2.3.0.sha256
rtk proxy tar -xzf harness-relay-macos-0.2.3.0.tar.gz
```

Enter the extracted harness-relay directory. Set ROOT to a dedicated absolute path outside the package, owned by your account with mode 0700. The default is shown below. For a trial, use a fresh short path. Use the same ROOT and interpreter throughout. Inspect every proposed change before applying it with the user's permission.

```sh
rtk proxy python3 -IB setup.py verify
ROOT="$HOME/.local/opt/hrelay"
rtk proxy python3 -IB setup.py doctor --root "$ROOT" --json
rtk proxy python3 -IB setup.py install --root "$ROOT" --host codex --host ag
rtk proxy python3 -IB setup.py install --root "$ROOT" --host codex --host ag --apply
H="$ROOT/current/bin/hrelay"
rtk proxy "$H" --version
rtk proxy python3 -IB setup.py doctor --root "$ROOT"
```

- The plan lists the previous and proposed versions, managed files and manual steps. The launcher uses the Python interpreter chosen at installation. Do not move it. Repeating an identical install has no changes. Repeat install with `--host dsh` to add DSH. Host selection prepares files only. Each actual action still requires authorization.
- ROOT/current activates a verified slot in ROOT/versions. Each receipt.json records the interpreter, previous version pointer, hosts, owned paths, hashes and modes. ROOT/var isolates aliases and routing metadata from a manual installation. Avoid long paths for Unix sockets. Use H in every participating session. Never redirect HOME or invent a session ID.
- Doctor checks prerequisites, target paths and the local AG receiver. It creates no database and sends no agent messages. JSON ok means the diagnostic ran. Read checks and warnings before proceeding. If Python is missing, first check `python3 --version` in your shell. Inspect missing tools, PATH, conflicting files or stale receiver registrations. Stop only your own authorized instance before reloading.

## Compatibility and integration

| Component | What to do | Verification limit |
|---|---|---|
| Codex | Confirm CLI queue support. Invoke H inside the actual approved thread. | Queuing needs a separate check in the recipient thread. |
| Antigravity | The authorized host owner registers current/connect/sidecar.json under a free name in ~/.gemini/config/sidecars/NAME/sidecar.json. Start it in Automations. Check ag_receiver=ready with doctor. | Only the host-managed component has runtime access. Do not replace an existing registration. |
| DSH Desktop | Use receive for one ordinary message. current/connect/dsh.json locates the optional plugin. | Idle wake requires a separate grant, a loaded ordinary session and an approved adapter. Previously scoped to Desktop 0.15.0 / Harness 0.2.3-alpha.3. |
| Skill | Point the approved host to current/skills/harness-relay. Review SKILL.md. | Leave existing skills and global search paths alone. |
| MCP | Merge only command and args from current/connect/mcp.json into your approved client. | Plain stdio offers discovery and diagnostics. A trusted controller must verify every privileged request. |

The installer creates integration fragments without editing host settings. To stop or remove this profile, shut down its receiver, MCP process and optional plugin first. Remove only the registrations you created for this installation.

## Read-only scope comparison

Compare existing permissions only when scope is unclear. Ask only about gaps. The synthetic request below adds a margin change to a decision covering one title edit and one reply. Use H as configured above. From the extracted directory you can substitute `rtk proxy python3 -IB scripts/hrelay.py` for `rtk proxy "$H"`. Omit `--json` for bilingual text.

```sh
rtk proxy "$H" check-scope --json <<'JSON'
{
  "request": {
    "sender": "codex:11111111-1111-1111-1111-111111111111",
    "recipient": "ag:22222222-2222-2222-2222-222222222222",
    "business_workspace": "demo", "object": "card-7", "base_revision": "v6",
    "actions": [{"id":"op-1","action":"title"}, {"id":"op-2","action":"margin"}, {"id":"op-3","action":"reply"}]
  },
  "grant": {
    "ref": "decision-1",
    "sender": "codex:11111111-1111-1111-1111-111111111111",
    "recipient": "ag:22222222-2222-2222-2222-222222222222",
    "business_workspace": "demo", "object": "card-7", "base_revision": "v6",
    "limits": {"title":1,"reply":1}, "expires": 4102444800, "revoked": false
  },
  "history": [],
  "checkpoint": "initial"
}
JSON
```

Title and reply match. Margin falls outside the stated scope. Even an exact match leaves validity `unknown` for supplied data. Explicit revocation or expiry yields `invalid`. Only isolated tests exercise `valid` in simulation. A user role, relayed excerpt, digest, shared file, screenshot or bound MCP caller cannot establish the user's current decision.

**Exit codes**　A completed comparison exits with 3 to stop shell chains. Malformed input exits with 1 and argument errors with 2. Never use this report to trigger delivery, edits or replies. Sends and replies require a Link.

- Supply one UTF-8 JSON object on stdin, up to 65,536 bytes. Use short labels. Keep prose, secrets and credentials out. Output includes action labels, operation IDs and the reference label. The command never follows a reference, opens routing state or contacts a host.
- Use full session addresses for the task initiator and recipient. List a reply as its own action for this same pair. Compare business workspace, object and baseline exactly. Each requested operation consumes one unit against the stated per-action total. Unlisted actions are outside scope. A batch over the limit flags every operation of that action.
- Supply business history for this decision, e.g. `[{"id":"op-0","action":"title","state":"done"}]`. Completed operations count against limits. For `pending` or `unknown`, reconcile first, including retries with new IDs. Reused IDs also require reconciliation. An empty list reports no prior use. Omission yields `missing`. Keep business operation IDs separate from message and receipt IDs.
- Use an opaque `ref` label. Both `expires` and `checked_at` are Unix seconds. The decision expires at that exact second. Seek evidence for missing fields and request only the change in scope. Attach supplements to the existing action. Give new work a new ID. Check the user's scope, current host limitations and command approval separately. Two local confirmations only demonstrate cooperation.
- The default `checkpoint` is `initial`. Check fresh material at the last controllable point after waiting for approval (`after_approval`), reconnecting (`reconnect`) or handing over (`handoff`). Stop on `disconnected` or `takeover`. On revocation, stop affected sends and actions. Cancel pending operations in scope where possible. Use `approval_executes` when approval immediately launches work. No final recheck is guaranteed there. Verify in-flight operations at the business tool before retrying. Without reply authority keep the issue local.

### Host evidence

| Host | Controlled evidence | Remaining gap |
|---|---|---|
| Codex | App Server thread, project, turn and tool call | Verify human origin and later changes separately |
| Antigravity | Managed sidecar and PreToolUse identify the conversation and tool | Latest input and log location do not establish current authority |
| DSH Desktop | Workspace, tool call and message producer | External input can use the user role. A source label alone confers no authority |

This phase has no source reader. Stop if subsequent withdrawal or replacement cannot be checked. Keep full transcripts private.

## Manage a Link

**Archiving a chat leaves its Link active.** Messages may wake an archived Antigravity conversation and consume quota. Pause the pair to stop new traffic. A message handed to the host may still run. Reconcile its original ID instead of sending a probe.

Links start off. Each pair spans two different hosts in one installation under one trusted account. Run `whoami` in each original session. Each participant may use `register` to add its own alias. Confirm both sessions, workspaces and two-way permission with the user. A Link grants no task, write, reply or spending authority. Session variables and aliases are local routing claims. Another process with the same account's access can change local files or operate a host independently.

Set LEFT and RIGHT to verified full addresses or registered aliases such as `codex:@editor` and `ag:@writer`. Use the same local H in both sessions.

```sh
rtk proxy "$H" link enable "$LEFT" "$RIGHT"
rtk proxy "$H" link status
```

Review the two full IDs and the quota warning before confirming once in a terminal. Noninteractive use returns a preview. After user approval, repeat the first command with `--confirm "$CONFIRM"` using the returned confirm value. It binds a preview to a pair and state. It cannot establish human approval. Never auto-confirm. Status is read-only and lists enabled and paused pairs.

- `link pause "$LEFT" "$RIGHT"` stops new sends and replies in both directions and retains the binding. Use enable to resume only while authorization holds.
- `link revoke "$LEFT" "$RIGHT"` retires the pair. New approval is required to link again. Historical receipts retain their scope, but retired message IDs cannot authorize replies.
- Both operations work offline. Use the original IDs if aliases changed. Unregistering an alias does not revoke a Link.

New sessions, forks and other installations inherit no grants. Original pairs persist across restarts. Recheck identity, workspace and current permissions. A local transition cannot recall an operation already handed off. Hold if evidence is missing, a component is incompatible or the result is uncertain. Do not redeliver automatically.

The initial target is CLI messaging between existing Codex and Antigravity App sessions. Use the matching App-managed sidecar and `agentapi send-message`. AG discovery lists local aliases only. Resolution does not establish availability. Global AG title search, project creation and strong attachment are unavailable. MCP and DSH retain isolated checks. MCP also requires trusted per-call identity. Creation is limited to explicitly approved empty Codex or DSH sessions. DSH wake requires a Link managed in the same isolated `--state-dir` and a compatible runtime with `node:sqlite`.

## Roles and stop conditions

Use the existing task brief to identify both parties, object and revision, allowed and excluded actions, approval source, time or usage limits, shared stop conditions and where to check them. Reuse Fieldcase contracts and handoff records or local equivalents. Routine work needs no new contract. Share only approved references after checking disclosure and read permissions.

- **Default to one executor.** The side with verified instructions and write access reviews suggestions and applies changes. The other side may review and suggest a diff within its read-only scope. Without reply permission, keep the result local. Feedback cannot restore write access.
- **Split execution when each side has its own approval.** Each side verifies its actions, objects and limits. Keep one writer per workspace. After the previous writer stops and hands back control, check write access, revision and pending operations before writing.

Each side stops on learning of a task-wide pause. For a write pause, a paused participant or a withdrawn permission, stop affected actions and dependent steps. Continue only independently authorized work whose shared conditions still hold. If scope is unclear or required evidence is unavailable, pause affected actions. Business approvals and Link state are separate. Silence cannot establish continuing authority.

- A edits a document. B has independent approval to review v6 and reply once. If only writing pauses, B may finish the review and reply. A still needs permission to resume writing. A task-wide pause stops B too.
- A releases an API. B maintains examples in another workspace. If only the release pauses, B may still fix typos under independent approval. Checks requiring the new API must wait.

Reconcile an uncertain save before retrying. Verify permission to resume and check rollback authority separately. Neither arrangement proves independent verification of a single shared grant.

## One authorized round trip

These commands send real messages over an enabled Link. Use the approved entry H and full address TARGET. Keep private content and credentials out of messages and metadata.

- With identity, target and permission established, send once with `rtk proxy "$H" send "$TARGET" "$NOTE"`.
- Use the envelope ID as MID. Only the original recipient, authorized and sure no reply was sent, may run `rtk proxy "$H" reply "$MID" "$ACK"` once.

Ordinary messages need no handoff. For recovery, retain distinct 24-character lowercase hex IDs beforehand. Add `--id "$MID"` to send and `--id "$RID"` to reply. Keep separate safeguards for installation, maintenance, session creation and explicit wake.

- Preview with `--dry-run` as needed. It cannot reserve IDs, detect duplicates, pin aliases or prove delivery. Pass the candidate ID explicitly to reuse it. Recheck the full address after an alias change.
- Skip lookups when the envelope, replies and handling records suffice. An incoming message does not rule out a prior reply. With only the original ID, use `receipt "$MID"`. If both IDs are known and in doubt, check them together. An empty ordinary reply list can hide pending attempts.
- CLI `receipt` and `aliases` (including authorized `--state-dir` use) and MCP `receipt` are read-only. Other operations, including resolution, sending or previewing, can initialize or prune local state. Avoid them when local writes are prohibited.

### Waiting for a reply in Codex

When `codex queue` succeeds, hrelay reports `queued`. This confirms enqueueing only. `receipt` checks delivery records and links without returning the text. `receive` is for DSH only. Plan for native delivery in a later turn after the active turn ends. Another message may arrive first. Automatic resumption after unloading or interruption is not guaranteed.

- After a successful send, continue independent work. If only the reply is outstanding, keep the original message ID and task, report “sent, awaiting reply” and end the turn normally. No need to see `queued` for the reply first. Do not poll, cancel the task or close the chat.
- Report a confirmed pre-dispatch failure as unsent. For `pending`, `unknown` or uncertain outcomes, check the original ID. If unresolved, report delivery unconfirmed and do not resend. Honor monitoring and deadline commitments. Hand back control, preserve the work and reconcile outstanding writes or record the blocker.
- Do not read the host’s private queue database. When the native reply arrives in the original thread, check both endpoints, the reply ID, `reply_to`, task and round. Recheck authorization and deduplicate by reply ID. Verify any completed actions against business records without repeating them.

### Resume after interruption

Reuse the existing profile. Recheck the changed session, workspace, component binding and authorization. An installed entry, discoverable instructions, receiver availability and permission to act are separate observations. Local receipts remain readable offline. Reload a receiver only when authorized, after the old one exits. A new session needs its own authority.

| Evidence | Next step |
|---|---|
| This attempt stopped before dispatch | Check earlier attempts and the active grant before deciding to proceed. Reconnection never sends a message |
| Pending, unknown or DELIVERY_UNCERTAIN | Reconcile by the original message ID and actual receipt. Do not resend |
| Accepted or queued | Verify the original envelope and response in the receiving session. Late replies stay with their original round |
| Save outcome unclear | The business tool checks its operation ID, log, object and revision. Review existing work once. Hold on changed versions, unclear authority, takeover or outstanding actions |

With only the original MID, use `rtk proxy "$H" receipt "$MID"` when needed. Ordinary receipts include `unconfirmed_replies` only for visible attempts still pending or uncertain, for example:

```json
{"replies": [], "unconfirmed_replies": {"pending": 1, "unknown": 0}}
```

Counts require a retained ordinary reply, matching parent, reversed endpoints and the same scope. They reveal no pending IDs or text. The CLI must identify one of the two participants. MCP rechecks scope on each call. A missing field, expired record or empty result cannot rule out an earlier reply. Confirmed and unconfirmed replies can coexist. Handoffs keep their existing `receipts` and `association`.

The host bridge keeps a message ID before forwarding a live send or reply to its MCP worker. Worker loss ends affected waits and invalidates old bindings. Use `RelayError.mid` when available. WORKER_DISCONNECTED describes a broken channel only. Reconcile interrupted dispatches as DELIVERY_UNCERTAIN. If the original ID is lost, refer to the work record. Do not infer it from a request ID, alias or timestamp. Keep separate MID and RID values ahead of time for recovery across caller restarts.

### Check a specific reply

Use distinct original and reply IDs on the same CLI instance. This optional flag is CLI-only. MCP-bound exchanges stay in their original scope.

```sh
rtk proxy "$H" receipt "$MID" --reply-id "$RID"
```

One read transaction checks reversed endpoints, `reply_to` and any handoff binding. The top level remains the original receipt. Inspect `reply_check.result` even after a successful exit.

| Result | Next step |
|---|---|
| matched | Reuse the existing record. Check transport state, actual receipt and task evidence. |
| not_found | No current reply was found for that ID. Check the original work record before drawing conclusions. |
| pending / unknown | Reconcile the existing attempt by its original ID. Do not resend. |
| needs_review | Stop and check the relationship, visibility or handoff evidence. |

Queries neither reserve IDs nor authorize delivery. Delivery still checks duplicates. CLI failures retain `error` and existing exit conventions, with `code` and `next` for recovery. Check the instance for STORE_MISSING, access for ACCESS_DENIED, and original records for RECEIPT_NOT_FOUND. Preserve the store for STORE_INVALID, STORE_BUSY or STORE_UNAVAILABLE. Check the affected endpoint for RECEIVER_UNAVAILABLE. Reconcile DUPLICATE_ID and DELIVERY_UNCERTAIN without retrying. MCP rechecks identity on each call and withholds out-of-scope details.

Read-only queries never initialize, repair or prune the store. One 30-day cutoff applies to originals and linked records. Later writable connections remove expired messages and related metadata. Read only the supported rollback-journal format. Stop on WAL or damaged stores without changing the database mode.

Ordinary DSH requires an authorized `receive --from codex:UUID --timeout 180` already waiting. Replies are separate operations. For optional idle wake, see the adapter and grant format in [README.md](README.md). Do not start or install the plugin on ordinary receive. Both CLI and MCP use local data, but scoped MCP exchanges require matching host bindings and cannot be continued by CLI.

## Maintenance and recovery

Keep the full new distribution. Even after rollback, uninstall with a tool that recognizes every installed version. Legacy records retain their original inventories. The extra runtime.py.LICENSE covers only the new bootstrap for a legacy archive. Uninstall preserves edits with their notice. If a managed notice is changed or missing, protect edits and restore the notice from the trusted matching release first.

From the trusted unpacked installer, preview each command in sequence. If approved, repeat the same command with --apply and verify before continuing.

```sh
rtk proxy python3 -IB setup.py upgrade --root "$ROOT"
rtk proxy python3 -IB setup.py rollback --root "$ROOT"
rtk proxy python3 -IB setup.py disable --root "$ROOT"
rtk proxy python3 -IB setup.py uninstall --root "$ROOT"
```

1. To test upgrade independently, choose a second empty LAB root. Import the approved 0.1.4.0 tarball using `install --host codex --archive "$OLD" --root "$LAB"` with the usual preview and apply. Only the pinned legacy manifest is accepted. The 0.2.3.0 launcher manages the unmodified legacy payload. Manual installations are left in place.
2. Run the lifecycle above against LAB. Check --version, whoami and existing data after upgrading. A switch interrupted before activation can be resumed with the same plan. Check the active slot first after an uncertain outcome. Resolve user edits or conflicts before any switch. Rollback refuses targets without Link enforcement. Keep both slots and disable the profile if necessary. No old messages or aliases grant permission. Confirm each intended pair after upgrade.
3. After disable, verify current is absent and the component is offline. Reinstall the identical version and host set to re-enable. Uninstall revokes outstanding pairs and removes only unchanged managed files. Verify your custom files and var data remain. Check your host registrations and processes separately.
4. Record operating environment, observed delivery, replies, manual steps and any unverified hosts. Synthetic tests cannot establish real delivery. Host identity, workspace authority and document access are independent. The transport does not grant permission.

## Development checks

`doctor` reports `checks.execution` and `status` reports `observation`, each with a source, target and Unix timestamp in seconds. Path writability describes the current process and location only. Turn permissions and per-command approvals remain unknown without reliable evidence. A Full access label, previous approval or successful query cannot authorize delivery. If the host blocks launch, the caller reports that event separately.

Report the error, impact and known IDs. The user decides on investigation, escalation or a PR. Do not dispatch help, retry or contact maintainers automatically. Use doctor for installation, status for components and whoami for identity only as needed. The following checks are for maintainers.

The 0.1.3.0 controlled trial covered six directed routes. The 0.1.4.0 isolated CLI trial covered handoff, a blocked preview and a single real write. Neither proves a fresh installation, cold startup, unattended cross-host authorization or a universal MCP client. Run the packaged tests listed in the Chinese guide with HRELAY_TEST_014_ARCHIVE set to the trusted old tarball to include the legacy upgrade and blocked downgrade check.
