# hrelay 0.2.3.0

[English](README.en.md) · [安装与维护](harness-relay/README.md) · [MIT](LICENSE) · [图稿许可](assets/brand/NOTICE.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/hrelay-readme-banner-dark.svg">
  <img src="assets/brand/hrelay-readme-banner-light.svg" alt="消息发往指定会话，回信关联原消息" width="100%">
</picture>

hrelay 帮助同一受信 macOS 账号下的 Agent 跨宿主发送消息、关联回信。首选 Codex 与 Antigravity 两个已有会话。同宿主走原生通路。使用 hrelay 无需另装治理或浏览器工具。

**归档不会停信。** 首次接线后按[管理通信关系](harness-relay/README.md#管理通信关系)核准两个完整地址，启用一次。已归档会话仍可能被唤醒并消耗额度。暂停或撤销可以停止双向新投递。

## 取得和使用

首发仅面向 macOS。Windows 和 Linux 尚未验证。示例路径请按本机安装位置调整。

正式发布后从 [发行页](https://github.com/rainydesignstudio/hrelay/releases/tag/0.2.3.0) 取得 macOS 脚本包、SHA-256 和来源 JSON。核对可信摘要后解包，按指南预演、安装并接入接收端。保留完整解包目录。Python 3.10+，宿主、账号和许可自备。

获得双方许可后，用无敏感内容做一次往返。在原线程核对实际正文和回复关系。入队不代表实收。退出前收尾在途，停止本次接收端并撤下本次登记，再预演停用或卸载。保留数据和改件。

目标宿主及模型可能处理消息。受限材料须在安装、自动发现和发送前核可见范围，无法隔离就暂缓。各组件许可独立。DSH 和 MCP 目前以隔离复验为限。AG 仅支持既有会话定向投递。回退至缺少 Link 的旧版会被拒绝。

## 从标签构建

在干净的 Git 克隆中检出 0.2.3.0。仓根运行下列命令。OUT 为仓外已建空目录的绝对路径。没有 rtk 时去掉前缀。

```sh
rtk proxy python3 -IB package.py build "$(rtk proxy git rev-parse HEAD)" "$OUT"
```

产物含压缩包、外部摘要及来源 JSON。先比对提交与产品树，再核文件清单。按指南运行包内 Python 和 Node.js 测试。缺可信旧包时跳过相应用例，外部 SDK 互通另验。发布时保留版权和许可声明。
