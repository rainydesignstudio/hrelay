# Harness Relay 0.2.8.1

[中文](README.md) · [Agent instructions](SKILL.md)

Use one trusted local account. Use Python 3.10+ (3.13+ on Windows). The CLI and stdio server use the standard library. DSH wake and its tests need a runtime with node:sqlite. Examples include an optional `rtk proxy` prefix. Remove it if unavailable. Keep the extracted distribution as the maintenance tool.

Verify the 0.2.8.1 tag and published digest at [hrelay](https://github.com/rainydesignstudio/hrelay). Original hrelay material is under [MIT](LICENSE). Obtain hosts and external components under their own terms.

hrelay only delivers across different host types. Within one host, use native messaging even across workspaces. If unavailable, stop and report the gap. Do not relay through a third host. Across hosts, reuse the approved entry and routing store. Go to [daily messaging](#one-authorized-round-trip). In a new session check only relevant changes in identity, workspace, target and authority. Saved configuration does not guarantee a live receiver after restart.

## Choose a default mode

One installation includes all three modes. Set a default for this installation and override it for individual sending sessions. Replies keep the original message’s mode.

| Feature | Lite | Standard | Advanced |
|---|---|---|---|
| Local addressing, aliases, Links and messaging | Yes | Yes | Yes |
| Replies and duplicate protection | Until timeout or relay restart | By original ID | By original ID |
| Message metadata | Temporary memory only | Local, 30 days | Local, 30 days |
| Receipt history, handoffs and recovery | — | Yes | Yes |
| MCP and supported empty session creation | — | — | Optional |
| DSH wake and device pairing | — | — | Optional |

Choose Lite for quick exchanges, Standard for tracking work and resuming it later, or Advanced for extra integrations.
hrelay does not persist message bodies in any mode. Hosts may keep conversation history. Mode selection grants no communication or task permissions. Integrations require separate setup and depend on host and platform support.

**All three modes are included. Which default should this installation use?** Ask after showing this table unless the user already chose. Pass `--mode lite`, `--mode standard` or `--mode advanced` to install. Non-interactive setup without a choice exits without installing. Lite needs an existing Codex and AG pair and the AG receiver. Choose Standard or Advanced for DSH one-shot delivery.

### Send and reply in Lite

The examples below assume Lite for Codex with AG, Standard for AG with DSH. Use the authorized default in both preview and apply. See `hrelay mode list` and `hrelay mode show`. Use `hrelay mode set standard` or `hrelay mode clear` for this initiating session. Only change the installation default with explicit permission using `hrelay mode default lite`. Choices in `var/config.json` use full sender addresses. `var/relations.json` holds aliases and Links. Keep both private. For isolated source development, start in an empty dedicated HOME with `python3 -IB scripts/hrelay.py mode default lite` or another explicit choice. Do not reuse legacy manual directories. Use the CLI to avoid conflicting changes.

After Link approval, send once with `hrelay send TARGET "hello"`. The authorized recipient uses `hrelay reply MID "reply" --reply-ref REF` with the original Lite id and reply_ref. Do not copy an address from message text. The optional `--dry-run` reserves a Lite send ID in memory. Reuse that exact ID with `--id`, the same target and text. Each reference permits one reply at most for up to 48 hours. Receiver restart, Link changes or expiry invalidate it. A full window rejects new requests. With an uncertain result, stop and reconcile with the parties. Never retry with a fresh ID. Later receipt, handoff and history examples cover durable messages only. An existing durable exchange remains queryable after changing modes. MCP, creation, wake and peer connections require Advanced and their own approvals.

## Windows and Linux ARM64 candidates

Use the POSIX example with the linux-arm64 archive for offline Linux core checks. On Windows x64, verify the approved archive digest with Get-FileHash. Extract to an empty local directory. Use Python 3.13+ and a private per-user root. Keep each unpacked distribution. From harness-relay, preview mutations and append `--apply` only when authorized.

```powershell
$R = Join-Path $env:LOCALAPPDATA 'hrelay-lab'
python -IB setup.py verify
python -IB setup.py install --mode standard --root $R --host ag --host dsh
# After approved installation
python -IB setup.py doctor --root $R
python -IB setup.py run --root $R -- cli --version
python -IB setup.py run --root $R -- cli whoami
```

On Windows current is a pointer file. Substitute `python -IB setup.py run --root $R -- cli` for `$H`. Use the selected `versions/<target>/connect/` registration. Reload only this receiver after switching. Local pipes check the account SID. Ambiguous desktop binaries and unknown AG launchers fail closed. No general MCP identity claim. Use `python -IB tests/portable_test.py` with disposable profiles and a simulated transport. Never move installed slots between systems. Real host delivery needs separate verification.

### Local AG and DSH on Windows

Use a separate installation under one trusted Windows account. No intermediate package is required.

- For a new installation, select AG and DSH together as above.
- With AG active on this version, follow the maintenance precautions below first. From the original extracted directory, use the original Python to run `python -IB setup.py install --root $R --host dsh`. This keeps AG. Re-enable a disabled profile with its original settings first.
- For supported older AG installations use the original interpreter in the new directory. Run `python -IB setup.py upgrade --root $R` without `--host`. Verify before adding DSH. Rollback is blocked.

Refresh registrations from the target slot after each switch. Use `setup.py run` from the active version. Register the receiver only in AG. `connect/dsh.json` describes capabilities. No wake plugin is needed.

Check both native workspaces and compare each shell’s `whoami` with the exact original session. Confirm the pair, Link and actual send/reply permissions. Run `receive --from ag:UUID --timeout 180` inside DSH before AG uses `send dsh:session-UUID`. Retrieve the one-shot output, then use `reply` on the original ID only when authorized. Verify both native receipts with separate message IDs. If an acknowledgment is lost, check the original ID without retrying. Stop all waiters and receivers before maintenance. Windows DSH cannot use wake, cross-device delivery or Codex messaging.

## First setup and maintenance

Connect each required host and capability once per installation. Confirm that the host can find the matching guide and entry. Reuse a working installation without switching versions. After changes, verify only affected capabilities.

Use a trusted source for the archive digest. In an empty directory, verify the external checksum and extract the verified archive.

```sh
rtk proxy shasum -a 256 -c harness-relay-macos-0.2.8.1.sha256
rtk proxy tar -xzf harness-relay-macos-0.2.8.1.tar.gz
```

Enter the extracted harness-relay directory. Set ROOT to a dedicated absolute path outside the package, owned by your account with mode 0700. The default is shown below. For a trial, use a fresh short path. Use the same ROOT and interpreter throughout. Inspect every proposed change before applying it with the user's permission.

```sh
rtk proxy python3 -IB setup.py verify
ROOT="$HOME/.local/opt/hrelay"
rtk proxy python3 -IB setup.py doctor --root "$ROOT" --json
rtk proxy python3 -IB setup.py install --mode lite --root "$ROOT" --host codex --host ag
rtk proxy python3 -IB setup.py install --mode lite --root "$ROOT" --host codex --host ag --apply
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
| DSH Desktop | Use receive for one ordinary message. On macOS current/connect/dsh.json locates the optional plugin. | Idle wake requires a separate grant, a loaded ordinary session and an approved adapter. Previously scoped to Desktop 0.15.0 / Harness 0.2.3-alpha.3. |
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

### Unattended handoff

Only for work that must return while the operator is away, confirm the intended session can receive and report back to the original request. Identify the reviewer. Each side checks the current source, scope, count, expiry and withdrawals for the work and the reply separately. Reference the package, round and object in the handoff. State any missing return path before dispatch. Ordinary messages need no extra handshake.

- With permission to report but no verified write grant, stop the write. If disclosure is allowed, reply once to the actual MID with the reserved RID. Use only approved, readable evidence references.
- Without reply permission, send nothing. Reconcile uncertain saves first. Recheck after a prompt, reconnection or handover. Stop affected actions on revocation or takeover. For a new grant use a new round and check the existing business action ID before doing any work.
- Create AG sessions in the native app. Only with explicit approval select Turbo for that new session before its first message. Verify the project, full ID, effective preset, model and reasoning level before dispatch. Leave Auto controls and global defaults intact. Stop on a mismatch or unknown preset. Turbo grants no business authority and cannot promise prompt-free execution. Never click through an unattended test.

```sh
rtk proxy "$H" reply "$MID" --id "$RID" --handoff '{"result":"blocked","blocker":"write_unverified","next":{"actor":"owner","action":"verify"}}'
```

At the agreed checkpoint use `receipt "$MID"`. Match direction, parent, task, round, object and any corrections. Report a stated block only with a confirmed association and a reply containing `result=blocked`, `blocker` and `next`. Check evidence independently as needed. Missing fields flag `incomplete_blocker`. Reconcile unavailable evidence, uncertain delivery or conflicts. A queue entry, timeout or silence leaves work unconfirmed. Plain messages carry no structured result. Never resend, inspect private host queues or infer completion.

## Native delegation within one host (optional)

Use authorized native messaging. Prefer direct delivery. If the two sessions cannot exchange messages directly, an approved observer can forward through that same host. Each participant checks its own scope. Do not route through another host, invoke hrelay transport or fabricate hrelay records. Only the meaning of the handoff fields is reused.

1. **Choose the source.** Pin the source, target, scope, object, action and return path in the task package. Read only approved sessions and active tasks. Require native attribution, message boundaries and complete IDs. Only an explicit new assignment in the designated assistant output qualifies. Ignore ordinary chat, quotes, examples, attachments, forwarded notices and replies.
2. **Match the assignment.** Require the complete task code, round, unique target, object, baseline, business action ID, limits and acceptance criteria. Resolve the full native session ID. Prefixes, recency and task codes alone are insufficient. Recheck replacement sessions and their authority.
3. **Forward once.** Have a single writer reserve the source session and full source message ID in the existing project record before sending. Retain the target, task, round and native receipt locator. Without a target turn or matching readback, record `delivery_unknown` and reconcile the original. Never resend on uncertainty. Check completed and pending actions by project, object, baseline and stable business action ID before execution. A new message, round or executor does not clear prior work.
4. **Choose status codes explicitly.** Use `package` to locate a fixed task package verified by the participants. Without opt-in keep natural language and human review. Opt-in requires agreement on `native-status-v1`. Hold missing, conflicting or incompatible versions for review without fallback. Status grants no right to run, reply or resume. Honor a known stop immediately.

### Return only verified changes

Accept a report only from the original executor for the original delivery in this round. Match the full identities, version, round and parent. Keep prose separate and match `result` exactly. Any valid first report below confirms receipt and stops reminders. Before receipt, check or remind only as authorized. No extra echo is required.

| result | Handling | Allowed next results |
|---|---|---|
| `received` | Acknowledge intake only | `in_progress`, `blocked`, `ready_for_review` |
| `in_progress` | Relay progress only | `blocked`, `ready_for_review` |
| `blocked` | Require `blocker` and `next`. Stop affected work. Verify resolution and continuing authority within scope | `in_progress`, `ready_for_review` |
| `ready_for_review` | Require `evidence` and `next`. Submit for review | — |

Process an ID once. Relay the same result only on a substantiated change. For missing or conflicting codes, incompatible versions or illegal transitions, retain the original and review reason within scope. Preserve the last valid result and take no action. Reconcile late reports first. A `supplement` adds evidence only. A `correction` names the earlier report in `amends` and requires rechecking both adjacent transitions. A changed grant or scope starts a new round. Record return delivery and source processing separately. Human acceptance and publication are separate decisions.

### Fictional two-round example

The package limits the edit to row two and requires checking that other content is unchanged. This record is inert. In round one the worker may only report the missing write grant. After new user approval, a new message and round reference the same action. Verify prior work before editing once. The source checks the returned diff and leaves the result for human review.

<!-- native-example -->
```json
{
  "package":"case/p1", "version":"native-status-v1",
  "source":"source-08", "target":"worker-080", "task":"DOC-5",
  "object":"row-2", "action":"edit-42", "base_revision":"v1",
  "rounds":[
    {"round":1, "message":"m-1", "turn":"t-1", "reports":[
      {"id":"r-1", "reply_to":"m-1", "result":"blocked", "blocker":"write_unverified", "next":{"actor":"owner","action":"verify"}}
    ]},
    {"round":2, "message":"m-10", "turn":"t-10", "reports":[
      {"id":"r-2", "reply_to":"m-10", "result":"received"},
      {"id":"r-3", "reply_to":"m-10", "result":"in_progress"},
      {"id":"r-4", "reply_to":"m-10", "result":"ready_for_review", "evidence":"run/2#diff", "next":{"actor":"owner","action":"inspect"}}
    ]}
  ]
}
```

### Observation, sleep and recovery

Prefer reliable, approved native events when available. An optional observer can use `light`. An example uses a one-minute observation interval, a separate five-minute work check and a 30-minute quiet period. Choose local settings. This convention starts no timers.

- Only genuine new source content or a continuation resets the clock. Exclude echoes, rereads and target updates. Sleep only after a successful unchanged observation at or beyond the deadline. On failure or uncertainty keep the issue open. Never restart a paused observer automatically.
- The worker follows its own current authorization. Do not overlap active work. Retain recovery evidence and stop the worker's task timer on completion, an explicit stop or a real block. Observer sleep does not change the worker’s rights.
- Return a result directly against the original through an authorized native route when possible. Otherwise keep the result, evidence and outstanding return at the worker. Flag gaps before dispatch when automatic delivery is essential. On explicit resume check authority, stops, exact IDs at both ends, delivered and uncertain returns, actions and revisions. Reconstruct these facts after restart, replacement or context loss. Reconcile before filling gaps. Never resend on elapsed time alone.
- Only pass new information to authorized recipients. Check for direct delivery before forwarding after sleep. Record source processing after evidence review. Submission, receipt, processing, human acceptance and publication remain distinct.

## One authorized round trip

These commands send real messages over an enabled Link. Use the approved entry H and full address TARGET. Keep private content and credentials out of messages and metadata.

- With identity, target and permission established, send once with `rtk proxy "$H" send "$TARGET" "$NOTE"`.
- Lite requires the original ID and reply_ref. An acknowledgment consumes the sole reply. Switching modes cannot add history. For ordinary Standard or Advanced messages, only the authorized original recipient may use `rtk proxy "$H" reply "$MID" "$ACK"` once after ruling out a prior reply.
- For separate acknowledgment and delivery, check permissions, count and reviewers first. Only use verified structured support. Use distinct reply IDs under one original for the same pair. Amendments must cite an existing report. Check a separate route for a different reviewer.

Ordinary messages need no handoff. The following ID, preview and lookup rules apply to Standard and Advanced. For recovery, retain distinct 24-character lowercase hex IDs beforehand. Add `--id "$MID"` to send and `--id "$RID"` to reply. Keep separate safeguards for installation, maintenance, session creation and explicit wake.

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

Outside Windows, ordinary DSH requires an authorized `receive --from codex:UUID --timeout 180` already waiting. Replies are separate operations. For optional idle wake, see the adapter and grant format in [README.md](README.md). Do not start or install the plugin on ordinary receive. Both CLI and MCP use local data, but scoped MCP exchanges require matching host bindings and cannot be continued by CLI.

## Two-device pairing candidate

Disabled by default. Use two separate managed profiles for one operator, Mac Codex and Windows x64 Antigravity, on an approved private IPv4 network. Local Links and aliases do not grant remote access. No public listener, port forwarding or changes to system trust are required. Verify actual seats and workspaces independently. The trust boundary includes processes running under each trusted local account.

1. At each original workspace root run `H peer init --ip LOCAL_IPV4 --openssl ABSOLUTE_OPENSSL_PATH` with trusted OpenSSL 3. H is the isolated CLI, on Windows the run prefix through cli. Certificates expire after 30 days. Exchange only the UTF-8 public JSON from `H peer offer` over an approved private channel. Offers contain workspace paths and seat IDs. Never copy credentials or private keys.
2. Use `H peer plan other.json --port PORT --expires UNIX_SECONDS` with a single approved port and an expiry within certificate validity. Share the same plan.json. Preview on both endpoints with `H peer enable plan.json`. Compare full fingerprints, instances, addresses, host types, seat IDs, paths, direction, port, expiry, generation and revision through a separate trusted channel. After explicit operator approval append `--confirm LOCAL_TOKEN` locally with each side's own value. A token never grants authority. Archived targets can wake and consume quota.
3. On Mac run `H peer serve`. Use an authorized, separate Windows AG automation with the verified Python executable and arguments -IB, absolute setup.py path, run, --root, profile path, --, cli, peer, connect. Start from AG Automations. Windows initiates the connection. Mutual TLS 1.3, exact certificates and matching plans are required. A disconnect ends the session. Check current grants before restarting.
4. At the original workspace root use `H peer send MID -` or `H peer reply RID MID -` with text on stdin. Keep unique 24-digit lowercase hexadecimal IDs. Read `H peer receipt MID` locally. After a lost acknowledgement the original sender can reconcile with `H peer check MID` on reconnect. Do not replay or change IDs. Verify actual intake separately. Preserve unknowns for review.
5. Inspect `H peer status`. Either operator can issue `H peer pause` or `H peer revoke` offline. Local stop takes effect first. Without confirmation stop the other endpoint separately. Resume by pausing both sides and approving the next revision with unchanged parameters. After revocation, revoke both ends, regenerate keys and pair again. Do the same for identity, workspace or expiry changes. Previously dispatched work cannot be recalled.
6. Revoke, reconcile and stop both workers before maintenance. Revocation removes local keys. The separate peer ledger retains deduplication and retirement metadata, never text. Do not restore older data over it. Same-version recovery must not reactivate a pair. Local commands never fall back to a remote transport.

Use a trusted OpenSSL 3 at HRELAY_TEST_OPENSSL and run `python3 -IB tests/pair_test.py` for loopback-only TLS tests with temporary keys. Real host delivery requires separate evidence.

## Maintenance and recovery

Keep the distribution. Uninstall with a tool recognizing all slots. Check legacy inventories separately. The extra runtime.py.LICENSE covers the new bootstrap for legacy packages only. Preserve edits and their notices. Restore damaged notices from trusted matching originals first.

Stop sending. Writes can purge messages older than 30 days. Preserve a read-only record first and reconcile outstanding deliveries by ID, even if expired. For paired devices verify revocation and key removal on both sides. Stop waiters, this receiver and its MCP server. Preserve the latest `var/`, receipts and registrations. Upgrade with the same interpreter and hosts. Aliases, unexpired messages and Links carry over.

Managed 0.2.7.1 imports aliases and Links and defaults to Advanced without enabling integrations. Existing 0.2.8.0 retains config.json, relations.json, overrides and stops. Stop on missing or invalid controls. Never recover permissions from a stale ledger. For 0.2.3.0 follow only a tested path in the release notes or stay put. No 0.2.8.0 download is needed.

Rollback is blocked for all earlier releases, including 0.2.8.0. On interruption stop traffic and check current and the latest data. Before activation reconcile changes, preview again and resume only the same target. Stop on conflict. After activation preserve new records and revocations and recover the same version as below. Never repoint current or replace newer data.

Transport states alone prove no handback. Check receipt and reply at the endpoints. Upgrading a recognized older Link installation rejects unsettled records and counts expired ones separately. Rollback does not report that count. Never erase records to proceed. Reload only approved receivers and check the process and doctor. For 0.2.3.0 check registration and process separately.

Choose only the required operations below. Preview each from the trusted unpacked installer. If approved, repeat with the same arguments and `--apply`, then verify.

```sh
rtk proxy python3 -IB setup.py upgrade --root "$ROOT"
rtk proxy python3 -IB setup.py disable --root "$ROOT"
rtk proxy python3 -IB setup.py uninstall --root "$ROOT"
```

1. Only for optional development checks, import the verified 0.1.4.0 archive into an empty LAB root with `install --host codex --archive "$OLD" --root "$LAB"`. Only the pinned legacy manifest is accepted. The launcher and data are isolated. The legacy payload and manual installs remain unchanged.
2. Check version, identity, defaults, overrides, Links and original IDs. If offline, check registration, interpreter and instance before an approved same-version reload. Protect damaged slots. Do not assume install can repair them.
3. `disable` detaches the entry point. Check that `current` is absent and the receiver offline. Re-enable an intact profile with `install` using the same version and settings. `uninstall` revokes enabled and paused Links and removes only unchanged managed files. Check registrations, processes, edits and retained `var/` separately. Never clear data without permission.
   Before an approved revoke and reinstall, run link revoke per full pair, even for initial or post-revocation previews omitted from link status. Normal managed mode uninstall rotates the relation instance. Some 0.2.7.1 previews survived. Check independent profiles separately. Discard every old preview. Stop on doubt. Reinstall the same version in the same root, check the latest ledger and confirm only newly authorized pairs with fresh previews.
4. Record operating environment, observed delivery, replies, manual steps and any unverified hosts. Synthetic tests cannot establish real delivery. Host identity, workspace authority and document access are independent. The transport does not grant permission.

## Development checks

Optional trusted fixtures use absolute paths. HRELAY_TEST_014_ARCHIVE is a 0.1.4.0 archive. HRELAY_TEST_0230_DIR, HRELAY_TEST_0261_DIR, HRELAY_TEST_0270_DIR, HRELAY_TEST_0271_DIR and HRELAY_TEST_0280_DIR point to matching unpacked harness-relay directories. Skips are not passes. See [offline checks](README.md#研发诊断与复验).

`doctor` reports `checks.execution` and `status` reports `observation`, each with a source, target and Unix timestamp in seconds. Path writability describes the current process and location only. Turn permissions and per-command approvals remain unknown without reliable evidence. A Full access label, previous approval or successful query cannot authorize delivery. If the host blocks launch, the caller reports that event separately.

Report the error, impact and known IDs. The user decides on investigation, escalation or a PR. Do not dispatch help, retry or contact maintainers automatically. Use doctor for installation, status for components and whoami for identity only as needed. The following checks are for maintainers.

The 0.1.3.0 controlled trial covered six directed routes. The 0.1.4.0 isolated CLI trial covered handoff, a blocked preview and a single real write. Neither proves a fresh installation, cold startup, unattended cross-host authorization or a universal MCP client. Run the packaged tests listed in the Chinese guide with HRELAY_TEST_014_ARCHIVE set to the trusted old tarball to include the legacy upgrade and blocked downgrade check.
