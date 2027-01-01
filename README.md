# hrelay 0.2.8.1

[English](README.en.md) · [安装与维护](harness-relay/README.md) · [MIT](LICENSE) · [同宿主原生委派与接续](harness-relay/README.md#同宿主的原生委派可选) · [图稿许可](assets/brand/NOTICE.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/hrelay-readme-banner-dark.svg">
  <img src="assets/brand/hrelay-readme-banner-light.svg" alt="消息发往指定会话，回信关联原消息" width="100%">
</picture>

hrelay 帮助同一受信本机账号下的 Agent 跨宿主发送消息、关联回信。首选 Codex 与 Antigravity 两个已有会话。同宿主走原生通路。使用 hrelay 无需另装治理或浏览器工具。

## 选择默认模式

一次安装包含三档。默认模式适用于本机这套安装，新发消息可按发起会话单独设置。回复沿原消息的模式处理。

| 功能 | Lite | Standard | Advanced |
|---|---|---|---|
| 本机寻址、别名、Link 和收发 | ✓ | ✓ | ✓ |
| 原路回复与防重 | 限本次往返，超时或重启失效 | 按原号核查 | 按原号核查 |
| 消息元数据 | 仅临时内存 | 本地 30 天 | 本地 30 天 |
| 历史回执、交接与恢复 | — | ✓ | ✓ |
| MCP、受支持的空建会话 | — | — | 可选 |
| DSH 主动唤醒、跨设备配对 | — | — | 可选 |

只传话选 Lite。需要日后查账、追踪交付或可靠接续选 Standard。需要高级接线选 Advanced。
hrelay 三档均不持久保存消息正文。宿主可能保留会话记录。选档不授予通信或业务权限，扩展须另行接入，适用范围依宿主和平台而定。

**这套安装包含三档。你希望默认用哪一档？** 首装未选时在会话展示上表并立即询问。已选不重问，安装时传 `--mode lite`、`--mode standard` 或 `--mode advanced`。非交互未选不写入。Lite 仅限本机 Codex 与 AG，需既有 AG 接收器。DSH 单次收件选 Standard 或 Advanced。

**归档不会停信。** 首次接线后按[管理通信关系](harness-relay/README.md#管理通信关系)核准两个完整地址，启用一次。已归档会话仍可能被唤醒并消耗额度。暂停或撤销可以停止双向新投递。

可选[跨设备配对候选](harness-relay/README.md#跨设备配对独立候选)仅面向同一使用者的 Mac Codex 与 Windows AG，默认关闭。0.2.6.0 在专用两席实测两个方向及重连。

## 取得和使用

macOS 为既有平台。Windows x64 原生适配与 Debian ARM64 离线核心为候选，Windows 本机 AG ↔ DSH 可选单次收件，0.2.6.0 已实测。Windows Codex 暂未实证。示例路径请按本机安装位置调整。

正式发布后从 [发行页](https://github.com/rainydesignstudio/hrelay/releases/tag/0.2.8.1) 取得对应平台的脚本包、SHA-256 和来源 JSON。核对可信摘要后解包，按指南预演、安装并接入接收端。保留完整解包目录。Python 3.10+（Windows 3.13+），宿主、账号和许可自备。

获得双方许可后，用无敏感内容做一次往返。在原线程核对实际正文和回复关系。入队不代表实收。退出前收尾在途，停止本次接收端并撤下本次登记，再预演停用或卸载。保留数据和改件。

目标宿主及模型可能处理消息。受限材料须在安装、自动发现和发送前核可见范围，无法隔离就暂缓。各组件许可独立。[离席交付](harness-relay/README.md#离席任务的回报)需先核回报权。AG 仅支持既有会话定向投递。

派前核回报次数、对象和权限。Lite 的一次回信若用于收件，之后不能沿该原件交卷。多次回报须预先核实可用的结构化交接或其他获准回程。

Windows 的 AG 与 DSH 单次收件选 Standard 或 Advanced。旧装先按原宿主升级并核验，再增选。0.2.7.1 首迁保留完整能力，已有三档沿用原设置。0.2.3.0 先查本版发行说明的已验路径。无需取得 0.2.8.0。本版拒退，见[恢复指南](harness-relay/README.md#升级回退和停用)。

## 从标签构建

在干净的 Git 克隆中检出 0.2.8.1。仓根运行下列命令。OUT 为仓外已建空目录的绝对路径。没有 rtk 时去掉前缀。

```sh
rtk proxy python3 -IB package.py build "$(rtk proxy git rev-parse HEAD)" "$OUT" --system macos
```

产物含压缩包、外部摘要及来源 JSON。先比对提交与产品树，再核文件清单。按指南运行包内 Python 和 Node.js 测试。缺可信旧包时跳过相应用例，外部 SDK 互通另验。发布时保留版权和许可声明。

另两种归档用 --system windows 或 --system linux-arm64。三种包使用相同的已核 Python 源，目标能力以相应平台验收为准。
