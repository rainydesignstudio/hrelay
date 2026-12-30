# hrelay 0.2.7.1

[English](README.en.md) · [安装与维护](harness-relay/README.md) · [MIT](LICENSE) · [同宿主原生委派与接续](harness-relay/README.md#同宿主的原生委派可选) · [图稿许可](assets/brand/NOTICE.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/hrelay-readme-banner-dark.svg">
  <img src="assets/brand/hrelay-readme-banner-light.svg" alt="消息发往指定会话，回信关联原消息" width="100%">
</picture>

hrelay 帮助同一受信本机账号下的 Agent 跨宿主发送消息、关联回信。首选 Codex 与 Antigravity 两个已有会话。同宿主走原生通路。使用 hrelay 无需另装治理或浏览器工具。

**归档不会停信。** 首次接线后按[管理通信关系](harness-relay/README.md#管理通信关系)核准两个完整地址，启用一次。已归档会话仍可能被唤醒并消耗额度。暂停或撤销可以停止双向新投递。

可选[跨设备配对候选](harness-relay/README.md#跨设备配对独立候选)仅面向同一使用者的 Mac Codex 与 Windows AG，默认关闭。0.2.6.0 在专用两席实测两个方向及重连。

## 取得和使用

macOS 为既有平台。Windows x64 原生适配与 Debian ARM64 离线核心为候选，Windows 本机 AG ↔ DSH 可选单次收件，0.2.6.0 已实测。Windows Codex 暂未实证。示例路径请按本机安装位置调整。

正式发布后从 [发行页](https://github.com/rainydesignstudio/hrelay/releases/tag/0.2.7.1) 取得对应平台的脚本包、SHA-256 和来源 JSON。核对可信摘要后解包，按指南预演、安装并接入接收端。保留完整解包目录。Python 3.10+（Windows 3.13+），宿主、账号和许可自备。

获得双方许可后，用无敏感内容做一次往返。在原线程核对实际正文和回复关系。入队不代表实收。退出前收尾在途，停止本次接收端并撤下本次登记，再预演停用或卸载。保留数据和改件。

目标宿主及模型可能处理消息。受限材料须在安装、自动发现和发送前核可见范围，无法隔离就暂缓。各组件许可独立。[离席交付](harness-relay/README.md#离席任务的回报)需先核回报权。AG 仅支持既有会话定向投递。

Windows 可同时新装 AG 和 DSH。本版已有 AG 可增选 DSH。旧装先按原宿主升级，核验后再增选。无需中间包。公开 macOS 0.2.3.0 用户请先核对发行页的直升与恢复验证，未覆盖就保留原版。内置回退仅限回执直属且兼容的 0.2.7.0，不能退至 0.2.3.0。保全最新账本，卸载重装后须重新核准通信。

## 从标签构建

在干净的 Git 克隆中检出 0.2.7.1。仓根运行下列命令。OUT 为仓外已建空目录的绝对路径。没有 rtk 时去掉前缀。

```sh
rtk proxy python3 -IB package.py build "$(rtk proxy git rev-parse HEAD)" "$OUT" --system macos
```

产物含压缩包、外部摘要及来源 JSON。先比对提交与产品树，再核文件清单。按指南运行包内 Python 和 Node.js 测试。缺可信旧包时跳过相应用例，外部 SDK 互通另验。发布时保留版权和许可声明。

另两种归档用 --system windows 或 --system linux-arm64。三种包使用相同的已核 Python 源，目标能力以相应平台验收为准。
