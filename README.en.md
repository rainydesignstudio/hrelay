# hrelay 0.2.3.0

[中文](README.md) · [Setup and maintenance](harness-relay/README.en.md) · [MIT](LICENSE) · [Artwork terms](assets/brand/NOTICE.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/hrelay-readme-banner-dark.svg">
  <img src="assets/brand/hrelay-readme-banner-light.svg" alt="A message reaches the selected session and the reply links back to the original." width="100%">
</picture>

Exchange messages and link replies between agents under one trusted macOS account. Start with existing Codex and Antigravity sessions. Use native messaging within one host. No governance or browser tool is required.

**Archived conversations can still wake and consume quota.** Follow [Manage a Link](harness-relay/README.en.md#manage-a-link) to approve two verified addresses once. Pause or revoke the pair to stop new traffic both ways.

## Get started

The first release targets macOS only. Windows and Linux are untested. Adjust example paths to match your installation.

After publication, download the macOS script archive, SHA-256 file and source JSON from the [release](https://github.com/rainydesignstudio/hrelay/releases/tag/0.2.3.0). Verify the trusted digest before extraction. Follow the guide to preview, install and connect the receiver. Keep the extracted directory. Supply Python 3.10+, your hosts, accounts and permissions.

With both sides authorized, exchange one harmless request and one reply. Check the actual text and reply link in the original thread. Queueing alone does not confirm receipt. Finish pending work, stop this receiver and remove its registrations before previewing disable or uninstall. Preserve data and edits.

Hosts and models may process messages. Check visibility before installing, discovering or sending restricted material. Withhold it if isolation is uncertain. Each component retains its own terms. DSH and MCP have isolated coverage. Use existing AG sessions only. Downgrade to pre-Link versions is blocked.

## Build from a tag

Check out 0.2.3.0 in a clean Git clone. Run at the repository root. Set OUT to an existing empty directory outside the checkout using an absolute path. Omit the rtk proxy prefixes if unavailable.

```sh
rtk proxy python3 -IB package.py build "$(rtk proxy git rev-parse HEAD)" "$OUT"
```

The build produces the archive, digest and source JSON. Compare the commit and product tree, then check the manifest. In an isolated checkout, run the [eight test commands](harness-relay/README.md#研发诊断与复验) from `harness-relay/` with Python 3.10+ and Node.js 24. The legacy test skips unless `HRELAY_TEST_014_ARCHIVE` points to a trusted 0.1.4.0 archive. SDK checks are separate. Preserve copyright and license notices.
