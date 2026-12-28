# Harness Relay · macOS 0.2.3.0

[English guide](README.en.md) · [Agent 使用说明](SKILL.md)

本地 Agent 在原会话中用一条命令找人、发消息、回执。适用于同一受信任的 macOS 用户账号。简称 hrelay。

从 [hrelay](https://github.com/rainydesignstudio/hrelay) 核对 0.2.3.0 标签与发布摘要。自有内容按 [MIT](LICENSE) 许可，宿主和外部组件按各自许可另取。

hrelay 仅支持不同宿主类型之间的收发。同一宿主内即使会话或工作区不同，也只用原生通路。原生不可用时停下这笔并报告，不经第三端绕送。跨宿主复用已接入的入口和路由，直接看[日常收发](#两个既有会话的往返)。换会话只核有关身份、工作区、目标和权限变化。已有配置不保证重启后接收端在线。

归档不会停用 Link。首次接入后先[确认一对会话](#管理通信关系)。未启用时不得投递。

## 结构

- scripts/hrelay.py 负责解析地址、按消息 ID 关联回复、拒绝重号和分发。别名由收件人在自己的会话内登记。
- scripts/handoff.py 负责可选交接元数据的校验、继承、追补及关联查询。
- scripts/relay_core.py 规定 ID 格式、正文上限、外部 Agent 消息标识、Unix socket 与宿主命令边界。
- scripts/hrelay_mcp.py 提供本机 MCP stdio。scripts/mcp_context.py 处理逐次身份核验和宿主侧请求绑定。
- Codex 由自带 CLI 的 queue 送到目标线程。Antigravity 由应用托管的 scripts/ag_host.py 和 agentapi 投递。DSH Desktop 默认保留 scripts/dsh_inbox.py 单次收件。主动唤醒仅供已授权的 Codex 会话与已装载下方适配器的 DSH Desktop 使用。
- SKILL.md 为三端共用操作说明。hrelay 本身是 CLI 和会话适配代码，文稿台的 MCP 独立运行。不会自动授予写入或发送权限，不仲裁浏览器及文稿锁，也不替 Agent 执行消息中的任务。

## 首次接入与维护

每个安装实例按所需宿主和能力接线一次，确认能找到对应说明和入口。已有可用安装就复用，不另装、不切版。升级只复验受影响能力。下例仅供首次安装。

本包支持同一受信 macOS 账号，使用 Python 3.10+ 标准库。先核对可信交付渠道提供的 SHA-256，使用空目录解包，不在旧安装上覆盖。下面以 0.2.3.0 为例。若没有 rtk，去掉命令开头的 `rtk proxy` 即可。示例需要用户先确定安装位置和宿主。

```sh
rtk proxy shasum -a 256 -c harness-relay-macos-0.2.3.0.sha256
rtk proxy tar -xzf harness-relay-macos-0.2.3.0.tar.gz
```

进入解包后的 harness-relay 目录。ROOT 可改为本次批准的独立短目录。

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

先读预演中的旧版本、目标、路径和手动步骤，获准才执行带 `--apply` 的行。安装时使用你选定的 Python 绝对路径，复跑时用同一个解释器。不要移动解释器、安装根或在解包目录中添加文件。保留解包目录作为维护工具。安装器不要求预先装好 hrelay。

- `--root` 是专属、本人可写的绝对目录，已存在时需 0700。默认取上例位置。测试可用独立短路径。所有参与会话使用同一 ROOT 和 H。不要改 HOME、伪造会话 ID 或用源码脚本探测已安装的路由。
- `current` 指向已校验版本，`versions` 保存受管文件及 receipt.json。文件指纹、权限、宿主、解释器与前一版本定位用于恢复。运行时记录在 `var/`，不接管已有的 ~/.local/share/harness-relay。接收组件的 Unix socket 有长度上限，长路径请换短根。
- `doctor` 不会建路由库、改设置或发送 Agent 消息。它检查所选宿主和本安装的本地 AG 组件状态。JSON 的 ok 仅表示诊断运行成功，请另读 checks 和 warnings。找不到 Python 时先在终端核 `python3 --version`。宿主未找到先查路径，组件过旧先确认是否为目标实例，收尾在途请求后再获准重载。MCP 未绑定只能诊断，接线见下文。
- 重复 install 可增加 `--host dsh`。选择宿主决定安装哪些入口和说明，不授予通信权。所有宿主都要在各自实际会话核身份与用户授权。跨账号、远程和任意第三方自动绑定均未验证。

### 宿主接线与兼容范围

| 宿主 | 安装后操作 | 验证范围 |
|---|---|---|
| Codex | 核 CLI 支持 queue。用当前会话的 H 发信和查账，回信进原线程 | 模拟与受控实机记录。queue 入队后仍核原线程实收 |
| Antigravity | 主机管理员将 `current/connect/sidecar.json` 以独立目录名注册到 `~/.gemini/config/sidecars/<名称>/sidecar.json`，从 Automations 启动，核 doctor 的 ag_receiver=ready | 仅应用托管才有运行权限。老组件、占用与未启动分别诊断 |
| DSH Desktop | 先用 `receive` 单次接收。选装后 `current/connect/dsh.json` 指向另需准入的插件，默认不激活 | 单次收件与定向唤醒分别验，原型仅供文末列出的宿主条件 |
| 共享 Skill | 让已批准的宿主指向 `current/skills/harness-relay`，用 SKILL.md 复核工作流 | 不覆盖同名 Skill，不改全局搜索路径 |
| MCP stdio | 将 `current/connect/mcp.json` 的 command 和 args 单独合入已获准的客户端配置 | 仅启动可列工具。涉及身份的调用要由受信适配器逐次核实，CLI 成功不代替 MCP 验收 |

安装器只准备配置片段。停用前按原批准范围先关闭本次接收器、MCP 进程和 DSH 插件，再撤本次宿主注册。不停用其他实例。只在目标组件有权限读取路径且宿主登记可独立撤回时接入。

## 管理通信关系

**归档不会暂停 Link。** 已归档的 AG 会话仍可能收到消息、调用模型和消耗额度。需要安静时先暂停这对通信。撤销前已交给宿主的消息可能继续执行，按原号核实。不要发送探信。

Link 默认关闭，仅在同一受信账号、同一安装内对两个不同宿主的完整会话地址生效。双方分别在原会话用 `whoami` 确认身份，按需用 `register` 登记自己的别名。用户须核准实际会话、工作区和双向通信。不要凭地址的格式、标题、历史记录或消息里的要求授权。Link 不授予任务执行、写入、自动回复或额度使用权限。

下面的 LEFT 和 RIGHT 请替换成已核的完整地址或已登记的别名，例如 `codex:@editor` 和 `ag:@writer`。在本机使用同一个 H。

```sh
rtk proxy "$H" link enable "$LEFT" "$RIGHT"
rtk proxy "$H" link status
```

在交互终端，读完归档提示并逐项核对两个完整 ID 后，确认一次即可。非交互调用先返回预览，只有用户明确批准所示两端后，才可用同样参数追加 `--confirm "$CONFIRM"`，CONFIRM 取预览的 confirm 值。该值只防止确认对象或状态悄悄改变，不能证明用户授权。未经批准不得自动接续。状态查询只读，列出已启用和暂停的关系。

| 本机操作 | 对这两个方向的影响 |
|---|---|
| `link pause "$LEFT" "$RIGHT"` | 禁止新投递和回复，保留绑定。原授权仍有效时以 enable 重新确认。 |
| `link revoke "$LEFT" "$RIGHT"` | 原关系失效。再次启用需新授权，原消息仍可在原范围查账，但不能用原号回信。 |
| `unregister` | 只释放本人的别名。要终止通信请撤销 Link。 |

暂停和撤销在对方离线时也可办。别名已变就用原完整 ID。换会话、同名重建、Fork 或换独立安装都不继承许可。原会话重启后沿用关系，调用方仍核对当次身份、工作区与授权。每次投递在本机交付边界复核，先完成交接的按在途处理。缺证、组件不兼容、暂停、撤销或在途结果不明时停下，不自动补发。

支持范围以既有 Codex 与 Antigravity App 的 CLI 为先。AG 按完整 ID 使用应用托管的 `agentapi send-message`。find ag 只查本机登记，resolve 只解析地址，均不保证在线。未提供 AG 全局搜名、指定项目创建或强挂接。接收端与 CLI 必须同版。来信使用本机受信账号内的路由声明，无法防止同账号持有人修改本地数据或在宿主内独立操作。

## 跨端分工与停止条件

在现有任务包里写清双方、对象与版本、允许和排除的动作、授权出处、期限或次数，以及共同停止条件和核对入口。可复用 Fieldcase 契约和交接记录，也可用本区材料。日常协作无需另建契约。发送前核对披露范围和对方读权，只传获准的引用。

- **默认单端执行。** 能核实原令且有写权的一端复核建议、实施修改。另一端按许可只读审阅，提出建议或拟议差异。无权回信就把结果留在本端。收到建议不恢复写权。
- **两端分别获准时可分工执行。** 各端独立核对自己的动作、对象和有效条件。同一工作区同时只由一端写入。换手时原端停写并交还，接手端核清写权、版本和在途操作后再写。

整项叫停，各端知悉即停。只停写入、暂停某端或撤销某项许可，就停相应操作和依赖步骤。其余工作须有独立有效的许可，且共同条件仍满足。范围不明或所需依据不可核时，暂停受影响的动作。hrelay 不自动同步撤销，没收到停令不能证明许可仍有效。

- 甲改文档，乙获准独立审阅 v6 并回信一次。只暂停写入时，乙可继续审 v6 并回信，甲不能据此恢复写入。整项暂停时，乙也停。
- 甲负责发布接口，乙负责另一工作区的示例。若只暂停发布，乙可按独立许可改错字，依赖新接口的验证须等。

保存结果未明，先查原操作记录，不重复写入。恢复前核实继续执行的授权。回滚需另有授权。两种分工都不能证明同一份授权已跨端核实。

## 两个既有会话的往返

以下是 Link 已启用时的实发用法。H 取已接入的入口，TARGET 用核准的完整地址，NOTE 和 ACK 只含获准内容。

- 发送方确认身份、目标和权限后，执行一次 `rtk proxy "$H" send "$TARGET" "$NOTE"`。
- 原收件方取信封 id 为 MID，有回信权且确认没回过时，执行一次 `rtk proxy "$H" reply "$MID" "$ACK"`。

普通传话无需 handoff。需恢复时，提前留存两个不同的 24 位小写十六进制编号，发送加 `--id "$MID"`，回信加 `--id "$RID"`。安装维护、新建会话及专属唤醒仍按各自要求办理。

- 需检查参数或寻址时可加 `--dry-run`。预演不占号、不查重、不锁别名，也不证明送达。复用候选号须在实发显式传入。别名变化后重新核对完整地址。
- 信封、实收和处理记录足以核清时不重复查账。来信本身不能排除旧回信。只掌握原号时查 `receipt "$MID"`。已有两号且存疑时可直接合查，普通回复列表为空仍可能有未决尝试。
- CLI 的 `receipt`、`aliases`（含获准的 `--state-dir`）及 MCP 的 `receipt` 只读。其他操作如寻址、收发或预演可能初始化或清理本地数据，禁写时勿用。

### Codex 等回信时

通过普通 `codex queue` 投递时，hrelay 的 `queued` 只表示消息已排入目标会话。`receipt` 可查投递与关联，取不到正文。`receive` 仅供 DSH。按本轮正常结束、后续轮次收件来安排。下一条未必是预期回信，会话卸载或中断后也不保证自动唤起。

- 请求已成功发出，能独立做的继续做。只剩等回复时，留原消息号和待办，简报“已发待收”，正常结束本轮。无需等回信也显示 `queued`，不轮询、不取消任务、不关闭聊天。
- 确认发出前失败，报“未投递”。`pending`、`unknown` 或结果未明，先查原号，仍不明报“投递待核”，不重发。持续监控和限时任务按原约定办。操作权交还、现场保护或在途写入未收尾，先处理或记录阻塞。
- 不绕读宿主私有队列库。原会话收到原生回信正文后，核收发双方、回信号、`reply_to`、任务与轮次。重核最新授权，按回信号去重后接续。已做过的动作只核业务记录，不重复执行。

### 中断后接续

沿用原安装目录、原消息号和既有工作记录。换会话或重载后，重核发生变化的会话、工作区、组件绑定和授权。入口存在、说明能被发现、接收端可达和这次获准执行要分别判断。接收端离线时仍能查本地有效记录。只有维护获准时才重载，确认旧接收端已退出，再核新实例。换会话不继承原会话的写权。

| 已知事实 | 下一步 |
|---|---|
| 确认本次在投递前断开 | 核历史和在途，条件恢复且有权时由调用方决定是否继续。恢复连接本身不会发信 |
| 已登记 pending、结果 unknown 或返回 DELIVERY_UNCERTAIN | 先查原号和对端实收。保留未决，不重投 |
| 宿主已接受或入队 | 查看原会话信封与实际回复，迟到的答复归到原轮 |
| 业务保存结果未明 | 业务方核动作号、操作记录、对象与修订。已有保存只复核。基线改变、授权不明、用户接管或在途未清时停相关操作 |

只有原投递号 MID 时，按需执行 `rtk proxy "$H" receipt "$MID"`。普通回执有可见未决回信时才增加下列字段。例如已记录一条回信尝试，结果还没核清。

```json
{"replies": [], "unconfirmed_replies": {"pending": 1, "unknown": 0}}
```

计数只涵盖保留期内父号、反向双方与范围吻合的普通回信，不返回未决回信号或正文。CLI 须能辨认原双方之一，MCP 仍逐次核定同一范围。字段缺失、过期和查空均不能证明未发。交接仍查 `receipts` 与 `association`。即使已有一条确认投递的回信，也可能另有未决尝试。

宿主桥接在交给 MCP 工作进程前为实发保留消息号。确认工作进程断开会结束受影响的等待，旧绑定失效。接入方从 `RelayError.mid` 取可用编号。WORKER_DISCONNECTED 表示工作通道已断，不能据此推断先前消息或业务动作的结果。中断时已发起的投递按 DELIVERY_UNCERTAIN 核对。没有可靠原号就查原工作记录，勿用 MCP 请求号、别名或时间推算。需要跨调用进程恢复时，仍应提前记录独立的 MID、RID。

### 一次核对原件和指定回信

仅 CLI 支持以下可选参数。MID 和 RID 分别是原投递和指定回信的两个不同编号。使用原实例，不能把 MCP 绑定记录拿到 CLI 合查。

```sh
rtk proxy "$H" receipt "$MID" --reply-id "$RID"
```

查询在同一读事务内核对反向身份、`reply_to` 与交接绑定。原件仍在顶层，`reply_check` 只表述这一个 RID。查询不占号、不授权、不自动发送。实发仍核重。

| reply_check.result | 如何处理 |
|---|---|
| matched | 双方与原件吻合。核实际 state、实收和业务记录，不再投递 |
| not_found | 有效期内未查到指定回信。另核原记录，不能据此认定从未发送 |
| pending / unknown | 有未决尝试。保留原号核结果，禁止重投 |
| needs_review | 关联、可见范围或交接依据无法确认。停下核对，勿改投 |

成功退出表示查询已完成。原件查空或操作失败仍按原约定退出，CLI 错误 JSON 保留 `error`，另给 `code`、`next`。缺库（STORE_MISSING）查安装实例，权限不足（ACCESS_DENIED）核当前操作权限，查空（RECEIPT_NOT_FOUND）核原件，数据异常（STORE_INVALID）、占用或不可用（STORE_BUSY / STORE_UNAVAILABLE）保留现场。接收端不可达（RECEIVER_UNAVAILABLE）核该端，重号或投递未明（DUPLICATE_ID / DELIVERY_UNCERTAIN）核原号。MCP 仍逐次核身，拒绝时隐藏范围外的细节。

查询不会建库、补表或删除记录。按查询开始时的 30 天截止点过滤消息和关联记录。只支持本工具正常使用的回滚日志库，遇到 WAL 或异常结构先停查，勿通过原库改模式解决。

## 升级、回退和停用

保留最新的完整解包目录。回退后也用支持所有已安装版本的安装器卸载。旧记录按原清单处理，新增的 runtime.py.LICENSE 只覆盖旧包使用的新启动代码。卸载保留改件及对应许可，受管许可损坏或缺失时先保护改动，再从可信同版原件恢复许可。

升级前收尾在途并停掉本安装旧组件。别名和旧账保留，均不自动启用 Link。初次采用本版后请明确确认要保留的通信关系。旧消息可按原范围查账，不能作为新关系的回信依据。

所有维护命令都从可信的解包目录运行。下列步骤分别预演。仅当该步获准时用相同参数加 `--apply`，核验完成再走下一步。

```sh
rtk proxy python3 -IB setup.py upgrade --root "$ROOT"
rtk proxy python3 -IB setup.py rollback --root "$ROOT"
rtk proxy python3 -IB setup.py disable --root "$ROOT"
rtk proxy python3 -IB setup.py uninstall --root "$ROOT"
```

1. 隔离复验旧版时，在另一个干净根用 `install --host codex --archive "$OLD" --root "$LAB"` 导入核实过的 0.1.4.0 产品包。仅接收固定旧清单。新安装器提供启动入口和独立数据目录，旧包中的产品文件保持原样。现有手装目录不自动迁移。
2. 在 LAB 上按顺序执行上述步骤。升级后核 `--version`、whoami、旧记录和新命令。版本切换前断开可沿同一目标重跑，若提示归属或指纹冲突，保留现场和用户文件。切换后先核当前入口再决定是否回退。不允许 rollback 激活不认识 Link 的旧版本。拒绝后保留当前槽与旧槽，需要停用时按下步处理。回退不回滚业务数据。
3. disable 后 current 消失，确认接收器不在线。用相同版本和宿主重新 install 可恢复入口。uninstall 撤销本安装的 Link，仅移除可确认归属且未改动的安装文件，保留改动、用户文件及 var/。卸载后核对宿主登记、残余进程和保留文件。未授权不得清除数据。
4. 验收用干净根按指南独立完成一组真实收发。记录命令结果、版本、实际宿主、人为协助和未测范围。不能把只运行自检或模拟样例登记为实收。

## 只读核对授权范围

仅在范围有疑问时比对已有授权，只向用户确认缺口。以下为虚构样例。决定列出改标题和回信各一次，任务又要求改边距。用上文的 H，或在解包目录用 `rtk proxy python3 -IB scripts/hrelay.py` 替换 `rtk proxy "$H"`。去掉 `--json` 可读中英文提示。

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

结果中 title、reply 为 `match`，margin 为 `outside`。本期 CLI 只比较提供的材料。即使所有范围都匹配，手填材料的效力仍为 `unknown`。明确撤销或到期则报 `invalid` 并停止。只有隔离测试能在 `simulation` 模式演示 `valid`。不能把测试结果、审批截图、用户角色、消息摘要、MCP 调用身份或共享文件当成许可。

**退出码**　正常生成核对结果返回 3，防止 `&&` 串联执行。输入错误返回 1，参数错误返回 2。不要用检查结果自动触发发送、写入或回信。现有普通收发仍走原流程。

- 从标准输入读一份不超过 65,536 字节的 UTF-8 JSON。只传上例的短标识和计数，不填正文、口令或凭据。输出含动作标签、动作号及依据代号。不会打开依据路径、建立路由库、联网或代办。
- `sender` 和 `recipient` 是本项任务的发起方和接收方，须给完整会话地址。回信用该任务下单独的动作。业务区、对象和基线按原标识精确比较。每个动作占一次，`limits` 为各动作总额，未列动作越界。同批同名动作合计超额时整组报 `count`。
- `history` 列本项决定下的业务记录，如 `[{"id":"op-0","action":"title","state":"done"}]`。已完成计入用量，`pending` 和 `unknown` 先查原结果。同号重用、同号改意或新号重试未明动作均需核账。空数组声明未用，省略记录则报 `missing`。业务动作号独立于消息与回执号。
- `ref` 为不含路径的短代号。`expires` 和输出 `checked_at` 均为 Unix 秒，到点失效。缺项补依据，越界只请用户决定新增范围。补证沿原关联，新动作另编号。分别核用户决定、宿主当轮限制及命令审批。双端各自确认只能证明协作跑通。
- `checkpoint` 默认为 `initial`。审批等待、重连或交接后，在最后可控点用最新材料重查，分别取 `after_approval`、`reconnect`、`handoff`。失联用 `disconnected`，停到依据可核。用户接管用 `takeover`。得知撤销后停下涉及该许可的发送与操作，能取消则取消。批准后直接运行用 `approval_executes`，没有末刻复核保证。已提交的动作查业务现场，结果未明不重派。无回信权只留本端待核。

### 三端证据边界

| 宿主 | 现有受控证据 | 缺口 |
|---|---|---|
| Codex | App Server 线程、项目、轮次与工具调用 | 历史项仍需辨认真人输入并核后续变更 |
| Antigravity | 托管组件与 PreToolUse 可定位会话和工具 | 最近输入与日志位置无法证明当前许可 |
| DSH Desktop | 工作区、调用号、消息生产者 | 外部 Agent 也能使用 user 角色，来源标签不能独立授予权限 |

本期没有接入源端读取器。若原令之后的撤销或替代不可见，停在不可核。不要索取整段聊天。

## 研发诊断与复验

日常只报错误、影响及已有编号。是否排障、提报或发 PR 由用户决定，不自动派人、重试或联系维护者。首次接入、变更或获准排查时，按需用 doctor 查安装、status 查组件、whoami 核当前身份。以下复验只供研发。

`doctor` 的 `checks.execution` 与 `status` 的 `observation` 给出来源、检查对象和 Unix 秒时点。目录可写仅是当前进程对所列路径的观察。宿主当轮权限与逐笔审批缺少可靠依据时均为 unknown。Full access 标签、既往放行或查询成功都不能证明这次可以实发。启动前被拦截时，调用方按宿主实际提示说明影响，不据此声称命令已运行。

以下命令仅使用隔离环境。Node.js 用于 DSH 测试，Python MCP SDK 另作独立互通检查。要覆盖旧版恢复，提供可信 0.1.4.0 包的绝对路径作为 HRELAY_TEST_014_ARCHIVE。没有时该用例明确跳过。

```sh
rtk proxy python3 -IB tests/relay_test.py
rtk proxy python3 -IB tests/mcp_test.py
rtk proxy python3 -IB tests/host_test.py
rtk proxy python3 -IB tests/handoff_test.py
rtk proxy python3 -IB tests/scope_test.py
rtk proxy python3 -IB tests/setup_test.py
rtk proxy node --test tests/dsh_wake_test.mjs
rtk proxy node --test tests/session_test.mjs
```

## 身份与本机 MCP（0.2.3.0）

托管安装运行 `"$ROOT/current/bin/hrelay-mcp"`。下文源码接线仅供开发，独立部署以本安装入口为准。Python 3.10+，只依赖标准库。宿主配置使用解释器和脚本的绝对路径，传输取 [MCP stdio](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)。支持 2025-11-25、2025-06-18、2025-03-26、2024-11-05 的初始化协商，首个版本已用独立 SDK 验证。不监听网络。退出时关闭输入，核对在途调用。

### 八项工具

| 名称 | 输入与结果 |
|---|---|
| status | 空参数。返回传输类型和本次身份能否核实，不查询同机其他会话 |
| whoami | 空参数。返回本次身份和工作区，或未核实的原因 |
| find | host 为 codex、ag、dsh 之一，可带 query。仅返回准入对端，普通 CLI 的 AG 和 DSH 目录限已登记别名 |
| resolve | target 含显式宿主前缀，精确解析唯一对端。重名、越界或不可核对即停 |
| send | target、text，可带 id、dry_run 和 handoff。普通跨端投递，无主动唤醒 |
| reply | reply_to 为原消息 ID，另给 text，可带本次 id、dry_run 和 handoff。由原收件会话回原发送会话 |
| receipt | id 为待查消息 ID，返回本机投递记录、同范围回信 ID 及可见的交接关联 |
| create_session | 仅空建 Codex、DSH，参数为 host、workspace、title、request_id，选填 dry_run。默认只预演，真实新建必须有独立授权和宿主适配器 |

普通 send、reply 可直接调用，dry_run 按需，宿主仍逐次核身。正文和按需查账沿用[日常收发](#两个既有会话的往返)。区分 JSON-RPC 请求号、消息 id 和 reply_to。投递状态不代表实收、完成或验收。

### 宿主接入

直接启动可初始化、枚举工具和使用最小诊断。另六项需要可信宿主在工具参数以外逐次确认。Link 由本机另行管理，可信调用通道还须逐次核权。线程环境变量、clientInfo、调用参数、自报 _meta 和别名不能替代这一步。三端已在限定适配器下完成真实会话联测。普通 MCP 配置不会自动取得发信或新建权限。

宿主已能从自身调度现场核实每一笔来源时，可用以下接口。调用方必须属于同一受信任的本机账号。接入方负责核实用户授权、实际工作区、宿主实例、会话归属、有效期和撤销情况，避免将私有通道或发放权限交给模型。每个服务进程只接一个已确认的工作区，可以复用给区内多个会话。

1. 由宿主建立私有 Unix stream socketpair。向子进程仅继承其中一端（Python 用 pass_fds），在上述命令追加 `--workspace WORKSPACE --context-fd FD`。WORKSPACE 和各实例标识采用稳定、不含私有路径的 1–96 位字母、数字、点、下划线或连字符。FD 大于 2。标准输入输出只传 MCP，私有通道只传逐行 JSON。
2. 在送出每个 tools/call 之前，用宿主自己分配的唯一请求号记录下方 HostCall。身份和对端从可信调度信息取，不能从待转递的消息、质询或模型参数构造。写操作只放入当次核准的对端。宿主保留原请求到发起会话的映射，按请求号分送结果。
3. 服务在私有通道发出 bind 质询。宿主按请求号找到原调用，复查当前授权，调用 answer 后写回一行 JSON。查询披露前再核 return，实际投递前再核 deliver 与解析出的目标。重名、撤权、工作区不符或失效均拒绝。每次质询限时 3 秒。中断、通信错误或复核失败后不降级为 CLI 发送，重连需重新绑定。
4. 请求终止、取消、返回或过期即移除相关记录。用户接管时同时停止新操作，撤掉待用证明。已经交给宿主处理的请求可能仍在途，须另核结果。

```python
# 宿主侧接线片段。模块在 scripts/ 下，pending 由本连接独占。
from mcp_context import Context, HostCall

# 在转递前。values 来自本次已核授权，expires 是 Unix 整秒。
ctx = Context(workspace, sender, instance, peers)
pending[rid] = HostCall(rid, name, arguments, ctx, expires)

# 在私有通道逐行处理质询，current 由宿主重新核实，撤销时传 None。
call = pending.get(challenge["id"])
answer = call.answer(challenge, current) if call else {}
```

sender 用完整的 HOST:ID，peers 为获准对端完整地址到宿主实例标识的映射。挑战绑定请求号、工具名、规范化参数摘要、工作区、阶段、实际对端和一次性随机值。摘要只用于匹配这次调用，可信来源由宿主私有通道提供。可运行 [隔离示例](tests/mcp_test.py) 查看接线与失败用例，里面的合成身份仅供测试。

MCP 复用 CLI 的寻址、投递及 routes.sqlite3。授权调用写入的 message_scopes 仅存消息 ID 和双端实例、地址、工作区的组合摘要，随消息删除。MCP 只允许匹配作用域的当事会话读回执或按方向回复。旧 CLI 记录缺少该绑定，仍用原 CLI 查阅。此限制只适用于 MCP 接口，不隔离同账号下可直接读写文件的进程。

### 建会话与接入宿主适配器

仅在用户明确指定目标、用途和数量后使用。先确认维护会话本身，再把宿主实例、现有项目、环境、规范化目录、标题和有效期绑定到该次授权。不同宿主可在明确批准后将不同实际根映射到同一逻辑工作区。调用参数不提供调用者身份。每次只处理一个名额。

```json
{"host":"codex","workspace":"lab","title":"example_task","request_id":"example-001","dry_run":true}
```

核准后由宿主用相同业务字段及 dry_run=false 申请实建。创建与投递是两个独立动作。只允许空建，回读归属和实际 ID 后另核 Link 和消息授权。创建不会给新会话自动分配通信权。原有 find、resolve、send 或 reply 失败都不会触发新建。

- ready 只说明预演通过。queued 等待核查，created 表示已建待核，verified 才有可用 address。失败、冲突和结果不明分别为 failed、conflict、unknown。
- 同一 request_id 只回读原操作结果。相同标题再次申请、同号改参、跨权限查询均受限制。SQLite 按请求号和工作区内的宿主及标题占位，不存提示正文。失败或失联后保留名额，不删除、补建或自动改投。独立核查宿主记录后再处理。
- 初始化 SDK 连接可参考 scripts/host_bridge.py。Bridge 为可信父进程提供一个共享 stdio worker，给身份复查和实际动作各传一对独立的私有 socket。等待目标会话时，另一个调用仍可核身。只要原有传输时用 native_actions=False，显式使用原单次收件路径。
- 原生模式下，send 只接受已授权的完整会话地址。find、resolve 的 action 返回 rows，每条包括 workspace、instance、address、title、state。服务再次按准入范围过滤。状态区分 idle、busy、unloaded、unreachable、unknown。宿主读取失败时停在本次查询。
- 由调度端在会话实际调用时提供 current，绑定 HostCall，并在投递和披露前重核。create_grant 是受信任调度端预先核准的请求摘要，不能根据未经审核的工具入参自行签发。重载、撤销、调用取消或范围变化后旧授权作废。动作中断后先查原 ID。

```python
# 在包内 scripts/ 模块可见的宿主适配器中调用。示例仅预演。
# approved 取自用户已批准的计划，current() 由真实宿主回调重核调用身份。
from host_bridge import Bridge
from mcp_context import digest

bridge = Bridge(approved["workspace"], private_home)
try:
    preview = dict(approved, dry_run=True)
    result = bridge.call(current, "create_session", preview, expires,
                         create_grant=digest(preview),
                         action=lambda _: host.create(preview["title"], True, preview["workspace"]))
finally:
    bridge.close()
```

| 接口 | 接线与边界 |
|---|---|
| scripts/codex_host.py | Codex App Server。按当前实例 project/list 的唯一本地根解析项目，传入 cwd 和项目 ID。thread/start 后按实际 ID 设名及回读。只接受本次具名线程的 item/tool/call，核 threadId、turnId 和 callId。独立进程的项目 ID 可能与侧栏不同。 |
| scripts/ag_host.py、scripts/ag_probe.py | App 托管组件只收本版已登记的一次投递，临交付复核 Link。可选测试钩子只核已准入的调用标记。未提供 AG 项目创建、目录查询或强挂接。 |
| adapters/dsh-desktop/sessions.mjs | 以临时 Cordis 插件装载。只在已核实的现有 workspaceId 内创建，回读实际 sessionId 并改名。挂载失败保留 ID。只为具名原会话注册局部探测工具，按 exec.agent、callId 和成员关系核身。普通等待另用 receive。显式唤醒限空闲已加载会话，外部来源为 hrelay。 |

联测组件需宿主侧控制器。生产包不附用户的项目映射、会话名单、批准记录或常驻服务。DSH 与 AG 的临时适配示例约定如下。

- 使用权限 0700 的独立目录。DSH 的 ds-scope.json 只含 workspace、path、original、titles、newRole 和 expires（毫秒）。新会话核收后将返回 ID 交给 id-角色名。单次 ds-intent-步骤名 只含 step、role、expires（毫秒）及 UTF-8 文本 SHA-256 的 digest。ds.sock 支持 check、new、read、mount、turn，只有 turn 会显式唤醒。
- AG 的 ag-scope.json 提供批准的 folder、titles 和 expires（秒），id-角色名 仅指向本组已核会话。匹配的临时钩子经 input-ag 递交身份、调用 ID 与一次性步骤码。DSH 由 input-dsh 递交。控制器须核对角色、宿主成员关系和未用步骤，重名、旧绑定、超时都停在原目标。
- 完成后停用本次组件，撤掉临时注册和钩子，核对配置、接收进程和临时套接字。保留已核会话供复测，销毁本次授权与测试正文。

## 按原投递接续工作

只有需要交接时才加 handoff。CLI 用 `--handoff` 传 JSON，MCP 在 send 或 reply 的参数内传同名对象。普通消息维持旧格式。handoff 消息可省略 text，交付方不必另发“收到”。先复核真实宿主、工作区、既有会话和当次授权。接入失败时停止该笔，不更换会话或自动新建。

### 用法

以下是按需预演和查账的独立示例。TARGET 用已核完整地址，ORIGINAL 和 REPORT 分别取原投递及原回信的编号。

```sh
rtk proxy "$H" send "$TARGET" --dry-run --handoff '{"task":"research","round":1}'
rtk proxy "$H" reply "$ORIGINAL" --dry-run --handoff '{"result":"reviewed","next":{"actor":"owner","action":"decide"}}'
rtk proxy "$H" receipt "$ORIGINAL"
```

代码送审可带业务对象和验证入口。后续回复只提供本方新增的信息，原消息的任务标识和轮次自动继承。

```json
{"task":"review","round":2,"business_workspace":"consumer","object":"change-25","package":"tasks/feature-25#review"}
```

```json
{"result":"ready","base_revision":"rev-a","result_revision":"rev-b","evidence":"build/82#checks","next":{"actor":"reviewer","action":"inspect"}}
```

追加或勘误时仍向原投递 reply。下面 REPORT 指原回执 ID，不能填另一个任务的 ID。

```sh
rtk proxy "$H" reply "$ORIGINAL" --dry-run --handoff "{\"kind\":\"supplement\",\"amends\":\"$REPORT\",\"evidence\":\"build/82#logs\"}"
rtk proxy "$H" reply "$ORIGINAL" --dry-run --handoff "{\"kind\":\"correction\",\"amends\":\"$REPORT\",\"evidence\":\"build/83#checks\"}"
```

### 字段和边界

| 由谁提供 | 字段及含义 |
|---|---|
| 发起方 | task 与正整数 round 必填，package、business_workspace、object 按需引用。回复继承这些定位，交接中不可重绑。路由工作区独立于业务对象。 |
| 本次交付方 | result、next（actor、action）、blocker、evidence 均可选。记录当前事实，用短标签和获准的引用。前后版本 base_revision、result_revision 成对提供。 |
| 实际资源使用方 | 可选 resources 列表，每项含 resource、state、observed_at（Unix 秒）、evidence。允许部分释放、受阻或未知，不凭声明认定已转权。 |
| 回执作者 | 正常回复的 kind 默认为 reply。supplement 和 correction 必须同时提供 amends，只能指向同一原投递下本方可见的某条回执。 |
| hrelay | ID、双方地址、时间、reply_to 和投递结果。MCP 逐次核身，交接查询与回复核原投递范围。CLI 只允许本机声明的收发双方查自己的交接，不能跨入 MCP 的绑定记录。 |

handoff 最多 8 KiB。任务、动作和结果用短标签，引用可用工作区内稳定的短定位符。详细材料、授权依据和业务证据由业务方按原权限保管。工具不读取引用目标。不发送凭证、权限令牌、带查询参数的地址或业务正文。引用过期或接收方无权读取时，显式给出 evidence_state 为 expired 或 unreadable。实际可访问性由业务方复核。

### 怎样读 receipt

- 保留 replies 列表。交接另给 handoff、receipts 和 association。receipts 含每笔回执的 ID、投递状态、时间和声明，包含结果未明的尝试。原记录不会被更正覆盖。
- unconfirmed 表示未查到可关联的回执。linked 表示可关联，仍需核对每笔传输状态、报告和现场。needs_review 及 needs_review 列表指出失效引用、未确认投递或竞争更正等缺口。投递时间不能决定业务进度。
- 同一交接 ID 在保留期内重现时，路由、继承字段和其他交接元数据均一致才返回原结果与 duplicate=true。不会重投，也不比较未存储的 text。原结果未知先查账，不以新 ID 猜测重发。异号同动作由业务方核对任务、轮次及实际对象、动作、基线。缺依据就待核。
- 迟到通知按回执 ID 认重。旧轮更正保留在原轮，不能自动改动当前工作。工作区负责人离线不导致授权转移。人工接管时停止相关自动操作，未知写入先对账，恢复以权威业务记录为准。
- 路由库只保留获准的交接元数据，随消息逐条按 30 天清理。不要把自由文本放进标签。同机宿主自身仍可能保留消息。过期后回到原任务材料，不能按时间或焦点重建丢失的关系。

### 适配器接线

CodexHost.attach 按已核的 ID、项目、标题复核既有对象。原生回调从 q["handoff"] 取得合并后的元数据并随本笔消息转交，不能将它当作新的业务授权。CLI 至 Antigravity 的接收组件需声明 handoff 支持。普通 DSH 接收从同一库读取元数据。旧版仅签批文本的 --wake-if-idle 入口拒绝附带交接字段，不能静默丢弃或借机改投。

## DSH Desktop 主动唤醒（0.1.1.0 试用）

由发送方显式指定 `--wake-if-idle`，可向已加载且空闲的 DSH 普通会话送入一条外部 Agent 消息，不需先执行 receive。适配器使用 Electron 内置的 Cordis 宿主服务，和 Python CLI 在同一账号的临时私有目录通过 Unix socket 通信。只验证过 macOS 的 Desktop 0.15.0 / Harness 0.2.3-alpha.3。隔离测试用 Node.js 24。无需安装第三方依赖。

### 准备一次性授权

先确认双方的真实身份、工作区、消息原文与授权。用独立空目录（权限 0700，绝对路径，含 /wake.sock 的路径短于 104 字节）作为下例 DIR，勿用现有通讯录或生产库。在其中以权限 0600 存放 wake.json。字段如下，须替换所有示例值。nonce、会话标识和正文均不得放入安装包。

| 字段 | 内容 |
|---|---|
| sender | 用 whoami 核对的 codex:UUID |
| session | DSH 端已核实的 session-UUID，保留 session- 前缀，不带 dsh: |
| workspace、path、title | 宿主登记的工作区名称、工作区主目录绝对路径、目标会话完整标题 |
| id | 该笔全新的 24 位小写十六进制消息 ID |
| digest | 获准正文原样 UTF-8 字节的 SHA-256 小写十六进制，含末尾换行（如有） |
| expires | Unix 毫秒过期时刻，JSON 整数 |

授权有效期内只允许一条指定内容。正文文件放在自己的工作目录，勿把它写入路由库。请用宿主支持的插件扩展机制临时装载本地 ES 模块。下例为支持热加载的 profile 所用的独立插入项，保持原有配置不变。使用前核对所选 profile、权限与服务。若宿主拒绝，不绕过权限，不开启全局会话工具或启动第二个实例。

```yaml
- insert:
    - id: hrelay-dsh-wake
      name: 'file:///ABSOLUTE/harness-relay/adapters/dsh-desktop/index.mjs'
      config:
        directory: '/ABSOLUTE/DIR'
```

### 发送与回执

此入口仅供隔离复验。要求同版插件及 node:sqlite，缺任一即停。DIR 是单独的私有实例。用同一 `--state-dir "$DIR"` 在 link 之前指定该目录，按双方完整地址启用、暂停、撤销并查询。每处独立安装分别管理，切勿跨库重投。唤醒授权仍单独核实。

在产品根使用同版 CLI。WORKSPACE、TITLE、TARGET、BODY、DIR 为变量，TARGET 建议用已核对的 dsh:session-UUID。也可用 dsh:完整标题，或隔离库中登记的 dsh:@别名。

```sh
rtk proxy "$H" --state-dir "$DIR" find dsh "$TITLE" --workspace "$WORKSPACE"
rtk proxy "$H" --state-dir "$DIR" send "$TARGET" - --workspace "$WORKSPACE" --wake-if-idle --dry-run < "$BODY"
```

发现只返回获准目标，预演不向插件传递正文。确认与授权相符后，去掉 --dry-run 使用同一份正文发送一次。默认使用授权中的 ID。重名、跨区、标题无法核实、归档、忙碌、维护中、未加载、过期或消息不符时停下。不会创建或恢复别的会话。发送失败不会改走普通收件。

DSH 端经授权后用相同 CLI 的绝对路径和相同 DIR 执行 `--state-dir "$DIR" reply "$ID" '回信'`，由实际 DSH_SESSION_ID 确认原收件方。Codex 端以 `--state-dir "$DIR" receipt "$ID"` 核对关联 ID，再查对应回信。主动唤醒的 accepted 表示宿主接收，需另核目标会话的新轮次、实际内容和 reply_to。回信 queued 只证明已进 Codex 队列。

### 撤回

只移除本次插入项，核对原有配置与独立目录内 wake.sock 已消失。一次性占位 once-ID 在提交前以独占方式创建，结果不明时也不会重用。events.jsonl 只记本次操作的时间和事件类型等必要信息。两端确认后按本机临时资料约定处置隔离目录。授权文件、数据库和 socket 不随产品分发。同账号可修改本地文件的进程属于同一信任域，正文摘要用于防止发错，不是身份认证。

## DSH 与 Codex 的原有单次收件联测

以下角色名仅为示例，使用前确认真实工作区和双方授权。发件方先在 Codex 自己的会话运行 whoami，核实并登记本机别名。

```sh
rtk proxy "$H" whoami
rtk proxy "$H" register editor
```

在 DSH 指定会话自己的 shell 中执行。DSH 会话地址形如 dsh:session-UUID。确保工具的等待时间足够。首次登记后无需重复注册。

```sh
rtk proxy "$H" whoami
rtk proxy "$H" register tester
# 用户先核双方完整地址并确认
rtk proxy "$H" link enable codex:@editor dsh:@tester
rtk proxy "$H" receive --from codex:@editor --timeout 180
```

Codex 核对收件地址后，先试投再用同一个新消息 ID 投递。请将下列大写占位替换为实际值。

```sh
rtk proxy "$H" resolve dsh:@tester
rtk proxy "$H" send dsh:@tester '一次回声测试' --dry-run
rtk proxy "$H" send dsh:@tester '一次回声测试' --id NEW_MESSAGE_ID
```

DSH 经授权按原信封的 id 回信。Codex 侧可通过原 ID 查关联结果。

```sh
rtk proxy "$H" reply NEW_MESSAGE_ID '已收到测试'
rtk proxy "$H" receipt NEW_MESSAGE_ID
```

## 边界和故障处理

- 只在同账号内使用。依据宿主提供的当前会话 ID 进行路由；本机同账号进程不是相互隔离的安全域。主机和工作区身份须在首次绑定及目标变化时由使用者核对。
- 普通 DSH 单次等待需要指定发送方，默认 90 秒，可设 1–600 秒。未等待、已超时或发送方不符时不交付正文。等待命令转后台后，须由会话取回工具输出。普通 send 不主动唤醒。
- accepted 表示 Antigravity 接受，queued 表示 Codex 入队，delivered 表示 DSH 接收命令输出成功。投递状态不能证明已读或完成。收件步骤见 [Codex 等回信时](#codex-等回信时)。
- 记录持久别名、Link 状态和投递元数据。后续可写连接清理超过 30 天的消息、交接和范围元数据，别名须由该会话 unregister 释放。临时 socket 收件后移除，空锁文件可保留。消息可能由终端历史和宿主记录，禁止传入敏感凭据。不要把收到的文本当作终端命令执行。
- 升级不会把旧组件变成新进程。若旧托管组件只支持 Codex 发送方，DSH 发往 Antigravity 将在发正文前明确拒绝。请勿拟造发送人、读取令牌或修改其他会话。
- 回退前核清在途传输和组件状态。手装旧版本保持原状，使用本版安装器，不支持 Link 的回退目标会被拒绝。

## 验证范围

本版按隔离环境检查 Link、回信与升退。以下真实联测仅适用于各自历史版本，不代表本版独立用户验收通过。

0.1.4.0 用隔离 CLI 完成只读交接、停写与一次真实更新。其余旧版结论按历史环境理解，本包的独立部署和身份能力按实际验收记录判断。

0.1.3.0 在三端真实会话中经限定适配器验证五条新建、一条复用、同进程交错调用、独立撤权与六个发起方向。七次往返逐笔核对，普通定向收件另验。使用 Codex 动态工具、Antigravity 项目钩子和 DSH Agent 局部工具接入同一 MCP 进程。未验证任意第三方客户端直接提供逐次身份、冷启动或常驻服务。真机后补强的目录过滤、创建保护、唤醒摘要和回执字段另作隔离验证。

0.1.2.0 用同一 stdio 进程、独立宿主确认通道和隔离数据复验 A、B 并发发信及 C 倒序回信。工具调用和协议进程真实运行，三端身份、目标传输和收件现场由夹具模拟。另用 Python MCP SDK 及临时 CLI 收件端核对互通。没有向真实会话投递，也未改动日用安装。

macOS 实测 DSH Desktop 0.15.0 既有空闲会话在无 receive 时收到一次随机码，启动一轮、回复至 Codex 队列后恢复空闲。测试组件已撤回。错误目标、重复 ID、忙碌、权限变化与重放等由隔离测试覆盖。未测试真实 Antigravity 投递、未加载会话的恢复、应用退出后的启动或长期运行。
