# hrelay 0.2.8.1

[中文](README.md) · [Setup and maintenance](harness-relay/README.en.md) · [MIT](LICENSE) · [Optional native handoffs](harness-relay/README.en.md#native-delegation-within-one-host-optional) · [Artwork terms](assets/brand/NOTICE.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/hrelay-readme-banner-dark.svg">
  <img src="assets/brand/hrelay-readme-banner-light.svg" alt="A message reaches the selected session and the reply links back to the original." width="100%">
</picture>

Exchange messages and link replies between agents under one trusted local account. Start with existing Codex and Antigravity sessions. Use native messaging within one host. No governance or browser tool is required.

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

**Archived conversations can still wake and consume quota.** Follow [Manage a Link](harness-relay/README.en.md#manage-a-link) to approve two verified addresses once. Pause or revoke the pair to stop new traffic both ways.

The optional [two-device candidate](harness-relay/README.en.md#two-device-pairing-candidate) is off by default. It targets one operator with Mac Codex and Windows AG. A dedicated pair verified both directions and reconnection on 0.2.6.0.

## Get started

macOS remains the baseline. Windows x64 and offline Debian ARM64 core are candidates. Windows offers one-shot local AG ↔ DSH messaging. A local AG and DSH pair was tested on 0.2.6.0. Windows Codex remains unverified. Adjust example paths to match your installation.

After publication, download the appropriate script archive, SHA-256 file and source JSON from the [release](https://github.com/rainydesignstudio/hrelay/releases/tag/0.2.8.1). Verify the trusted digest before extraction. Follow the guide to preview, install and connect the receiver. Keep the extracted directory. Supply Python 3.10+ (3.13+ on Windows), your hosts, accounts and permissions.

With both sides authorized, exchange one harmless request and one reply. Check the actual text and reply link in the original thread. Queueing alone does not confirm receipt. Finish pending work, stop this receiver and remove its registrations before previewing disable or uninstall. Preserve data and edits.

Hosts and models may process messages. Check visibility before installing, discovering or sending restricted material. Withhold it if isolation is uncertain. Each component retains its own terms. Check reply authority for [unattended work](harness-relay/README.en.md#unattended-handoff). Use existing AG sessions only.

Check recipients, permissions and the number of reports before sending. A Lite acknowledgment uses the only reply. For multiple reports, verify a structured handoff or another approved return path first.

Choose Standard or Advanced for AG and DSH on Windows. Upgrade with existing hosts and verify before adding DSH. Upgrades from 0.2.7.1 preserve full capability. Existing mode settings carry over. For 0.2.3.0, check the tested path in the release notes. You do not need 0.2.8.0. Rollback is blocked. See [recovery](harness-relay/README.en.md#maintenance-and-recovery).

## Build from a tag

Check out 0.2.8.1 in a clean Git clone. Run at the repository root. Set OUT to an existing empty directory outside the checkout using an absolute path. Omit the rtk proxy prefixes if unavailable.

```sh
rtk proxy python3 -IB package.py build "$(rtk proxy git rev-parse HEAD)" "$OUT" --system macos
```

The build produces the archive, digest and source JSON. Compare the commit and product tree, then check the manifest. In an isolated checkout, run the [test commands](harness-relay/README.md#研发诊断与复验) from `harness-relay/` with Python 3.10+ and Node.js 24. Tests requiring unavailable trusted fixtures are skipped. SDK checks are separate. Preserve copyright and license notices.

Use --system windows or --system linux-arm64 to label the same verified Python source for another target. An archive label alone does not prove compatibility.
