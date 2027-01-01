# Harness Relay 0.2.8.1

[English guide](README.en.md) · [Agent 使用说明](SKILL.md)

hrelay 让同一受信本机账号下的 Agent 在原会话中跨宿主传话和回执。macOS 为基线，Windows x64 与 Linux ARM64 的适用范围见下文。

从 [hrelay](https://github.com/rainydesignstudio/hrelay) 核对 0.2.8.1 标签与发布摘要。自有内容按 [MIT](LICENSE) 许可，宿主和外部组件按各自许可另取。

hrelay 仅支持不同宿主类型之间的收发。同一宿主内即使会话或工作区不同，也只用原生通路。原生不可用时停下这笔并报告，不经第三端绕送。跨宿主复用已接入的入口和路由，直接看[日常收发](#两个既有会话的往返)。换会话只核有关身份、工作区、目标和权限变化。已有配置不保证重启后接收端在线。

归档不会停用 Link。首次接入后先[确认一对会话](#管理通信关系)。未启用时不得投递。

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

### Lite 收发

下文示例中 Codex 与 AG 新装用 Lite，AG 与 DSH 新装用 Standard。预演和应用都用你实际选的档。用 `hrelay mode list` 看能力，`hrelay mode show` 看当前有效档和来源。直接从源码做隔离开发时，在空白独立 HOME 先明确执行 `python3 -IB scripts/hrelay.py mode default lite`（或选择其他档），勿复用旧手装目录。发起席可用 `hrelay mode set standard` 单独覆盖，`hrelay mode clear` 恢复继承。明确获准才用 `hrelay mode default lite` 修改本安装的默认值。覆盖按完整发起地址保存在 `var/config.json`，共用别名和 Link 在 `var/relations.json`。请用命令维护，保护两份私有配置。

核准 Link 后用 `hrelay send TARGET "你好"` 发送一次。原收件方获得回信许可后，从原信封取 id 和 reply_ref，执行 `hrelay reply MID "答复" --reply-ref REF`。回信不接受另填收件地址。按需加 `--dry-run` 预演，Lite 会在内存保留发信编号。实发用 `--id` 沿用该编号及原目标、原文。每封最多回一次，最长 48 小时。接收组件重启、Link 变更或过期后旧引用失效。窗口满时拒绝新增。结果未明先核双方实收，不能换号补投。下文历史查询、交接、追补只适用于持久消息，换档后仍可查旧账。MCP、空建、唤醒和跨设备均须 Advanced 并另核权限。

## 结构

- scripts/modes.py 管配置，relations.py 管关系，lite.py 管接收器内存中的往返资格。
- scripts/hrelay.py 负责解析地址、按消息 ID 关联回复、拒绝重号和分发。别名由收件人在自己的会话内登记。
- scripts/handoff.py 负责可选交接元数据的校验、继承、追补及关联查询。
- scripts/relay_core.py 规定 ID 格式、正文上限、外部 Agent 消息标识、Unix socket 与宿主命令边界。
- scripts/hrelay_mcp.py 提供本机 MCP stdio。scripts/mcp_context.py 处理逐次身份核验和宿主侧请求绑定。
- Codex 由自带 CLI 的 queue 送到目标线程。Antigravity 由应用托管的 scripts/ag_host.py 和 agentapi 投递。Standard 和 Advanced 保留 DSH Desktop 的 scripts/dsh_inbox.py 单次收件。主动唤醒仅供已授权的 Codex 会话与已装载下方适配器的 DSH Desktop 使用。
- SKILL.md 为三端共用操作说明。hrelay 本身是 CLI 和会话适配代码，文稿台的 MCP 独立运行。不会自动授予写入或发送权限，不仲裁浏览器及文稿锁，也不替 Agent 执行消息中的任务。

## Windows 与 Linux ARM64（候选）

macOS 继续使用下方命令。Linux ARM64 先验离线核心，安装方式同 POSIX 示例，使用 linux-arm64 包。Windows x64 用本机 Python 3.13+、当前用户持有的独立本地目录。解包前用 Get-FileHash 比对已核准的发布摘要。下例在解包后的 harness-relay 目录运行，保留全目录及版本。每步变更先预演，核准后给同一命令追加 `--apply`。

```powershell
$R = Join-Path $env:LOCALAPPDATA 'hrelay-lab'
python -IB setup.py verify
python -IB setup.py install --mode standard --root $R --host ag --host dsh
# 以下在获准安装后运行
python -IB setup.py doctor --root $R
python -IB setup.py run --root $R -- cli --version
python -IB setup.py run --root $R -- cli whoami
```

Windows 的 current 是激活记录。用 `python -IB setup.py run --root $R -- cli` 替换下文的 `$H`。按安装结果 target 在 `versions/<target>/connect/` 取登记片段。只登记已核准的 AG 接收组件，切换后核实重载和同版入口。使用本机命名管道、账户 SID 与私有 ACL。桌面 CLI 多候选、启动脚本与已知格式不符时先停。MCP 不承诺跨平台宿主身份。`python -IB tests/portable_test.py` 仅用临时目录和模拟收件端，不代表真实投递。Windows、Linux 的首版不导入 macOS 的安装目录。

### Windows 本机 AG 与 DSH 单次往返

使用同一受信 Windows 账号下的独立安装，无需中间包。

- 新装按上例同时选 AG 和 DSH。
- 本版 AG 已启用时，先按下文维护要求停发、对账、停组件。用原解释器在原解包目录运行 `python -IB setup.py install --root $R --host dsh`，保留 AG。停用中的安装先按原配置恢复。
- 受支持的 AG 旧装先按下文维护要求在新版目录用原解释器运行 `python -IB setup.py upgrade --root $R`，不传 `--host`。核验后再增选 DSH。本版不支持回退。

每次切换都按目标槽更新登记，用激活版本的 `setup.py run`。仅在 AG 登记接收组件。`connect/dsh.json` 只描述能力，无需安装唤醒插件。

在两席自己的工具终端用上面的 CLI 核对 `whoami` 及实际工作区。原生复制的 DSH ID 应与工具身份一致。核准双方完整地址、双向 Link 和本次收发范围。DSH 先执行 `receive --from ag:UUID --timeout 180`，AG 再以 `send dsh:session-UUID` 发送，DSH 取回工具输出后获准才用 `reply` 回原号。用不同的预留号，核原生实收与关联。没有等待时不投递，超时、停撤或切换后须重新核权。丢确认只查原号。维护前停等待和组件。仅支持这对本机 CLI，Windows 不支持 DSH 唤醒、跨设备或 Codex 与 DSH 通信。

## 首次接入与维护

每个安装实例按所需宿主和能力接线一次，确认能找到对应说明和入口。已有可用安装就复用，不另装、不切版。升级只复验受影响能力。下例仅供首次安装。

以下示例使用同一受信 macOS 账号，使用 Python 3.10+ 标准库。先核对可信交付渠道提供的 SHA-256，使用空目录解包，不在旧安装上覆盖。下面以 0.2.8.1 为例。若没有 rtk，去掉命令开头的 `rtk proxy` 即可。示例需要用户先确定安装位置和宿主。

```sh
rtk proxy shasum -a 256 -c harness-relay-macos-0.2.8.1.sha256
rtk proxy tar -xzf harness-relay-macos-0.2.8.1.tar.gz
```

进入解包后的 harness-relay 目录。ROOT 可改为本次批准的独立短目录。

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
| DSH Desktop | 先用 `receive` 单次接收。仅在 macOS 选装后 `current/connect/dsh.json` 指向另需准入的插件，默认不激活 | 单次收件与定向唤醒分别验，原型仅供文末列出的宿主条件 |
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
- Lite 回信须原号和 reply_ref。发过“收到”就用完唯一回信，换档不能补历史。Standard、Advanced 普通消息仅原收件方获准且未回过时用 `rtk proxy "$H" reply "$MID" "$ACK"` 一次。
- 要先确认再交卷，派前核次数、回报权及每段核收人。仅在验证支持时用结构化交接，同一对端各阶段用不同回号关联同一原件。补充和更正须引用已有回执。不同核收人另核通路。

普通传话无需 handoff。以下编号、预演及查账规则适用于 Standard 和 Advanced。需恢复时，提前留存两个不同的 24 位小写十六进制编号，发送加 `--id "$MID"`，回信加 `--id "$RID"`。安装维护、新建会话及专属唤醒仍按各自要求办理。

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

## 跨设备配对（独立候选）

默认关闭。仅同一使用者的 Mac Codex 和 Windows x64 Antigravity 两个既有会话。接入受信设备的独立安装，限定两台主机的私有 IPv4 地址和一个临时端口。本机 Link、别名、凭据和旧消息不迁入。不要改全局信任库、开放公网或转发端口。会话归属和工作区由两端使用者核对，安装身份只覆盖本机受信账号，拥有同账号文件读写权的进程不彼此隔离。

1. 两端各自从实际会话的项目根运行 `H peer init --ip LOCAL_IPV4 --openssl ABSOLUTE_OPENSSL_PATH`。此节 H 代表已核准的本机隔离入口，Windows 用上方 run 命令至 cli。使用可信 OpenSSL 3 生成仅供本实例使用的 30 天证书。只交换 `H peer offer` 输出的公开 JSON，保留 UTF-8 编码。该材料含工作区路径和会话 ID，只能通过已批准的私密渠道交给对端，禁止转交私钥、宿主登录材料或全库。
2. 一端执行 `H peer plan other.json --port PORT --expires UNIX_SECONDS`，使用双方批准的未过期截止时点及端口，期限不超出证书有效期。将生成的同一份 plan.json 交双方执行 `H peer enable plan.json`。在独立可信界面比对完整指纹、实例、地址、双方宿主与会话、工作区、端口、方向、期限、代次和修订。本人明确批准后各自追加 `--confirm LOCAL_TOKEN`。两端确认值不同，必须各取自己的预览。确认值不能代替授权。归档仍可能唤醒并消耗额度。
3. 获准后 Mac 运行 `H peer serve`。Windows 端把本批专用 AG 托管组件的 command 设为实际 Python，args 依次为 -IB、匹配版本 setup.py 绝对路径、run、--root、本批根目录、--、cli、peer、connect。从 AG Automations 启动，禁止借用其他实例的运行环境。Windows 一侧主动连接，双方核 TLS 1.3 对端证书与同一配对摘要。断线时该连接结束，不保留离线正文队列。按原权限核对后再启动连接。
4. 原会话在项目根定向执行 `H peer send MID -` 或 `H peer reply RID MID -`，从标准输入读取正文。每个新动作预先保留独立的 24 位小写十六进制 ID。只在本端查 `H peer receipt MID`。回执丢失时，重连后仅从原发送端执行 `H peer check MID`。不重投，不换号。accepted、queued 均须补原生实收。unknown、记录缺失或范围变化时保全原件，人工核清。
5. `H peer status` 显示本端状态与对端停权确认。单端即可运行 `H peer pause` 或 `H peer revoke`。先落本端停权，在线时尝试同步。未确认时去对端核实并单独停权。暂停保留代次，恢复须两端均暂停后按同参数生成下一修订并重新确认。撤销后两端均须撤销、换证、重新配对。已交宿主的动作不能召回。变更工作区、身份或有效期也要重新配对。
6. 先撤销、核清在途、停止专用组件再维护。私钥留在本端，撤销时清理。独立 peer 账保留去重与停撤证据，不存正文，不用旧副本覆盖。同版恢复不得复活旧许可。普通本机命令不会自动转给远端。

在隔离环境用 `HRELAY_TEST_OPENSSL` 指向可信 OpenSSL 3，运行 `python3 -IB tests/pair_test.py`，只用回环地址和临时证书。回环、源码与安装复验均不证明两台实际宿主已经完成往返。

## 升级、回退和停用

保留完整解包目录。卸载须用认识全部安装槽的安装器。旧件按对应清单核对，runtime.py.LICENSE 仅覆盖旧包的新启动代码。保留改件及许可，受管许可异常先保护改动，再从可信同版原件恢复。

停发，按原号核清在途。写库命令可能清理超过 30 天的消息，先只读保全原账，超期未决也须查清。跨设备先核两端撤销和私钥清理。停本安装的等待、接收端和 MCP，保全最新 `var/`、回执和登记。升级沿用原解释器和宿主，保留别名、保留期内消息和 Link。旧版无 Link 时另核许可，新关系不能沿旧代回信。归档不会停信。

受管 0.2.7.1 首迁时从旧库取别名和 Link，默认 Advanced，不启用扩展。已有 0.2.8.0 保留 config.json、relations.json、会话覆盖及最新停撤。缺损即停，不从历史库恢复授权。0.2.3.0 只走本版发行说明实证覆盖的路径，未覆盖就保留原版，无需取得 0.2.8.0。

本版拒退所有旧版，包括 0.2.8.0。中断先停发，核 current 和最新数据。激活前核清变化并重新预演，只续同一目标，遇冲突即停。激活后保留新账和撤销记录，按下方同版流程恢复。禁止手改指针或覆盖新账。

accepted、queued 和 delivered 只表示传输进度。切换前核实收件、回信和交还。识别到受支持旧 Link 版时，升级检查未决并单列超期数量，拒退不提供该计数。未明先核原件，勿删账。只重载获准的原接收器，核实际程序和 doctor。0.2.3.0 接收器不报版号，另核登记和进程。

在可信解包目录中按需选择下列操作，逐项预演。仅在该步获准后用相同参数加 `--apply` 并核验。

```sh
rtk proxy python3 -IB setup.py upgrade --root "$ROOT"
rtk proxy python3 -IB setup.py disable --root "$ROOT"
rtk proxy python3 -IB setup.py uninstall --root "$ROOT"
```

1. 仅研发旧包验证可在另一空根用 `install --host codex --archive "$OLD" --root "$LAB"` 导入核实过的 0.1.4.0 包。仅接收固定旧清单。启动入口和数据目录独立，旧产品文件保持原样。现有手装目录不自动迁移。
2. 升级后核版本、身份、默认与覆盖、关系及原号。接收器未就绪先核原登记、解释器和实例，获准后重载同版。程序残缺先保全现场，不能假设 install 能补齐。
3. `disable` 只停入口。确认 `current` 消失、接收器离线，原配置完整时用同版 `install` 恢复。`uninstall` 会撤销启用及暂停的 Link，仅移除未改的受管文件。另核宿主登记、进程、改件和保留的 `var/`。未授权不得清除数据。
   获准停权重装前按完整地址逐对 link revoke，含仅预览及撤销后又预览的关系，link status 不列全。受管三档正常卸载更换关系实例。0.2.7.1 旧预览曾可用，独立目录另核。始终废弃旧预览。范围或结果不明即停。原根同版重装后核新入口与最新账本，仅对重新获准的关系取新预览并确认。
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

仅隔离验证。DSH 用 Node.js 24，外部 MCP SDK 另验。可选可信夹具取绝对路径。HRELAY_TEST_014_ARCHIVE 指向 0.1.4.0 包。HRELAY_TEST_0230_DIR、HRELAY_TEST_0261_DIR、HRELAY_TEST_0270_DIR、HRELAY_TEST_0271_DIR、HRELAY_TEST_0280_DIR 各指向对应版本解包的 harness-relay 目录。缺件跳过，不计通过。

```sh
rtk proxy python3 -IB tests/relay_test.py
rtk proxy python3 -IB tests/mcp_test.py
rtk proxy python3 -IB tests/host_test.py
rtk proxy python3 -IB tests/handoff_test.py
rtk proxy python3 -IB tests/native_test.py
rtk proxy python3 -IB tests/scope_test.py
rtk proxy python3 -IB tests/setup_test.py
rtk proxy python3 -IB tests/modes_test.py
rtk proxy python3 -IB tests/portable_test.py
rtk proxy python3 -IB tests/pair_test.py
rtk proxy node --test tests/dsh_wake_test.mjs
rtk proxy node --test tests/session_test.mjs
```

## 身份与本机 MCP（0.2.8.1）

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

## 同宿主的原生委派（可选）

控制席和执行席在同一宿主时，用宿主获准的原生接口。能直接沟通就直达。若双方无法直接互通，可以让获准的巡检席用原生能力转交。三席都要能核实各自的范围。不要调用 hrelay 跨宿主收发、借第三端绕送或伪造 hrelay 账目。以下约定只复用交接字段的含义。

1. **先定入口。** 任务包固定来源、目标、许可、对象、动作和回传条件。只读获准的会话和活动任务。宿主须能区分作者、正文位置和完整消息 ID。只认指定来源新发布的正式助手委派。普通对话、引用、示例、附件、转交通知和回执一律不触发。
2. **核对任务。** 正式委派写清完整任务码、轮次、唯一目标、业务对象、基线、动作号、范围及验收要求。按完整原生会话 ID 确认唯一目标。名前缀、最近活动和任务码都不能单独定位。更换会话须另核身份和授权。
3. **一次转交。** 在项目现有记录中先占用来源会话与完整源消息号，保留目标、任务、轮次和原生回执定位。并发由同一记录的唯一写者串行。缺目标轮次或回读无法核实时记 `delivery_unknown`，按原件查，不重发。实际执行还要按项目、对象、基线和稳定业务动作号核已办与在途。换号、换轮或换执行人不清除已办记录。
4. **状态码按需选。** 由 `package` 指向各方已核的固定任务包。未选择状态码时沿用自然语言、人工核实。选择后须一致约定 `native-status-v1`。版本缺失、矛盾或不兼容只留待核，不能退回猜测。代码只描述事实，不授予执行、回报或继续权限。已知叫停立即生效。

### 只回报有效变化

仅接收原执行席对本轮原投递的回执。完整核对身份、版本、轮次和父号，结果码与解释文字分开。启用后 `result` 逐字匹配，首报可用任一行并确认收件，立即停止催收。收件前也只在获准时核查或催收。无需另发回声。

| result | 接到后 | 可转至 |
|---|---|---|
| `received` | 只确认收到 | `in_progress`、`blocked`、`ready_for_review` |
| `in_progress` | 仅同步进展 | `blocked`、`ready_for_review` |
| `blocked` | 需 `blocker` 和 `next`，停止受阻动作。原范围内另核解阻和权限 | `in_progress`、`ready_for_review` |
| `ready_for_review` | 需 `evidence` 和 `next`，交卷待验 | — |

同号只核一次。同状态只有可核变化才同步一次。缺码、冲突、版本或转换不合约定时，按原读权保留原件及待核原因，不覆盖有效状态、不触发操作。迟到先核顺序。补证 `supplement` 不改状态，更正 `correction` 以 `amends` 指回原回执，复核前后关系。权限或范围变更另起一轮。记录回传结果和源端是否已处理。用户验收和发布另记。

### 两轮虚构例

项目包要求只改第二行，核对其余内容未变。以下是项目记录的摘录，示例本身不派发。第一轮只有回报权，执行席直接报告缺写权。用户另批后，第二轮用新的原生消息和轮次，核查同一动作未办再修改一次。交卷后源端查差异，保留待人验。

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

### 巡检、休眠与恢复

优先用宿主已获准且可靠的事件通知。没有时，独立巡检可选 `light`。示例用 1 分钟查活跃任务、5 分钟由执行席自查、30 分钟无变化时让巡检席休眠。各项目自定，使用约定不会启动心跳。

- 仅原始来源真实新增或续写重置计时。回声、重复读取和目标进展不续时。静默到期须成功查到无变化才休眠。读取失败或状态未明时保留待核，不判完成。停止或暂停后不自行恢复。
- 执行席只按自己仍有效的授权继续，同一任务在途不并发，完成、被叫停或确实受阻就保留恢复依据，停本任务的执行心跳。中转休眠不增减业务权。
- 交卷时已有获准直达路径就沿原生原件直回。没有则由执行席保存结果、证据和未回传记录。要求自动送达却无可靠回路时，派前说明。收到明确恢复指令后核对权限、最新停撤、双方完整编号、已送与待核结果、已办动作和版本。重启、换代或压缩上下文也先恢复这些事实。只补缺失项，未明先查，禁止凭时间重发。
- 只向有权接收的一方同步新增事实。若执行席直回，巡检席恢复后先确认源端实收，避免重复转交。源端核对证据后另记已处理。交卷、接收、处理、人验和发布各自独立。

## 按原投递接续工作

只有需要交接时才加 handoff。CLI 用 `--handoff` 传 JSON，MCP 在 send 或 reply 的参数内传同名对象。普通消息维持旧格式。handoff 消息可省略 text，交付方不必另发“收到”。先复核真实宿主、工作区、既有会话和当次授权。接入失败时停止该笔，不更换会话或自动新建。

### 离席任务的回报

只对要求离席交付的任务用这一步。发起人先确认原席可接收、可按原号回报，以及由谁核收。收件人按能独立核实的当前决定分别核对执行、回报的对象、动作、期限、次数和撤销。把任务包定位、轮次和对象写进 handoff。若无法核实回报通路，派前说明缺口，不能承诺离席交付。普通传话无需增加握手。

- 能核实回报权，缺写权时停止写入。允许披露原因时，仅沿原投递回一次。下例中 MID 取实际来件，RID 取本轮预留回信号。引用仅指向接收方可读的获准材料。
- 无回报权，连阻塞通知也不发。已有保存但结果不明，先核业务记录。等待审批、重连或换人后重核，撤权或人接管立即停相关操作。补权另起轮次，沿原业务动作号核已办结果。
- AG 使用原生建席。仅按本人批准在新席首次发言前选 Turbo，派前读回实际项目、完整 ID、预设、模型与推理档。保留 Auto 对照和全局默认。预设不符或无法确认则停派。Turbo 不授予业务权，也不保证工具免审批。不得代点来证明无人值守。

```sh
rtk proxy "$H" reply "$MID" --id "$RID" --handoff '{"result":"blocked","blocker":"write_unverified","next":{"actor":"owner","action":"verify"}}'
```

发起方按约定时点查 `receipt "$MID"`。核反向身份、父号、任务、轮次、对象及有效更正。关联明确且该回执中 `result=blocked`、`blocker` 和 `next` 齐备，才可报告对端声明的阻塞。需要时独立核证。缺字段标为 `incomplete_blocker`，缺证、传输未明或相互矛盾先核原件。仅入队、超时或沉默都只说明业务状态未确认。普通消息没有结构化状态。禁止重投、绕读宿主队列或用回信推定工作已完成。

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

本节不适用于 Windows。Windows DSH 仅与同机 AG 通信，见上方 Windows 说明。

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
- 别名和 Link 持久保留。仅 Standard 与 Advanced 把消息元数据写入本机消息库，后续写库时清理 30 天前的记录。临时 socket 收件后移除，空锁文件可保留。终端历史和宿主可能记录消息，禁止传入敏感凭据或将收件文本当作命令。
- 升级不会把旧组件变成新进程。若旧托管组件只支持 Codex 发送方，DSH 发往 Antigravity 将在发正文前明确拒绝。请勿拟造发送人、读取令牌或修改其他会话。
- 维护前核清在途传输和组件状态。手装旧版本保持原状。本版安装器拒绝回退至任何旧版，按同版流程恢复。

## 验证范围

本版 Link、回信、拒退及同版恢复的验证范围见同版发行说明。以下真实联测仅适用于各自历史版本，不代表本版独立用户验收通过。

0.1.4.0 用隔离 CLI 完成只读交接、停写与一次真实更新。其余旧版结论按历史环境理解，本包的独立部署和身份能力按实际验收记录判断。

0.1.3.0 在三端真实会话中经限定适配器验证五条新建、一条复用、同进程交错调用、独立撤权与六个发起方向。七次往返逐笔核对，普通定向收件另验。使用 Codex 动态工具、Antigravity 项目钩子和 DSH Agent 局部工具接入同一 MCP 进程。未验证任意第三方客户端直接提供逐次身份、冷启动或常驻服务。真机后补强的目录过滤、创建保护、唤醒摘要和回执字段另作隔离验证。

0.1.2.0 用同一 stdio 进程、独立宿主确认通道和隔离数据复验 A、B 并发发信及 C 倒序回信。工具调用和协议进程真实运行，三端身份、目标传输和收件现场由夹具模拟。另用 Python MCP SDK 及临时 CLI 收件端核对互通。没有向真实会话投递，也未改动日用安装。

macOS 实测 DSH Desktop 0.15.0 既有空闲会话在无 receive 时收到一次随机码，启动一轮、回复至 Codex 队列后恢复空闲。测试组件已撤回。错误目标、重复 ID、忙碌、权限变化与重放等由隔离测试覆盖。未测试真实 Antigravity 投递、未加载会话的恢复、应用退出后的启动或长期运行。
