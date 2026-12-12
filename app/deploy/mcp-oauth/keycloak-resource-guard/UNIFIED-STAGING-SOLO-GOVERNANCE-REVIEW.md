# Matrix PRP MCP 单人治理：项目级规范提案与 #533 首个非生产验收实例

状态：**REVIEW ONLY / NOT ACTIVE / LIVE BLOCKED**。本文件是独立治理变更提案，不是安装、签发回执、切换路由或合并 #533 的指令。拟将单人 Owner 治理扩展至整个 MCP 专项（源码、测试及生产变更的分类审批）；本轮实现与现场执行候选仍仅限 #533/#552 非生产合成账号只读验收。原 B2 控制器、生产发布锁、生产身份及路由均不得因本提案改变。

## 1. 背景与决策边界

原 [B2-RELEASE-GATE.md](B2-RELEASE-GATE.md)（blob 55a514eac775375b6caa28fedb98bed8bdf39294）和 [V2-GUARD-REVIEW-PLAN.md](V2-GUARD-REVIEW-PLAN.md)（blob 67ebb8ed3ac02dca0be587befec0e80e1a272c22）要求真实独立审批、实际安装证明及新鲜恢复证明。旧安装事务包含 18081/18082 与生产 Nginx 配套文件，不适用于当前 V31 统一入口 23080。历史 #95 comment 6409221071 记载原回执签发者未建立，不能靠复制或构造 JSON 修复。保留原门禁及回执路径；不能把本提案伪装为独立审查完成。

[SOLO-GOVERNANCE.md](../../../docs/dev-collab/SOLO-GOVERNANCE.md) 当前已实现的 Owner-authenticated Issue 路径面向协作任务，并不自动授予 MCP 主机权限。Owner 于 2026-12-13 01:21 CST 明确要求单人治理同样适用于 MCP；因此本提案将它作为项目级 MCP 治理原则，而不是将协作任务控制器直接复用于主机变更。复用其精确目标、Owner 身份、可信受保护主线执行、拒绝重放与 TOCTOU 检查原则。现有 unified-staging-uat.yml 仅允许固定只读 smoke，不能改作任意命令或共享配置写入通道。

Owner 于 2026-12-12 23:53 CST 明确批准 #533 测试范围（[审批](https://github.com/micor-cjj-spec/matrix-prp/pull/533#issuecomment-7654948983)）；23:55 CST 同意编制单人治理方案。两者不等于新控制器已经安装、原 B2 已通过或生产授权。单人治理承认缺少第二个人工审核这一剩余风险，不宣称自动测试等同第二人审核。

## 1.1 项目级治理原则与操作分类（拟议，尚未生效）

**单人 Owner 是 MCP 专项的唯一人工决策人。** 不将第二个 ChatGPT 会话、自动化测试或同一 Owner 的另一次操作冒充独立人工审批。将人工决策与机器证据分离；正式采用本规范后，属于明确批准范围的操作不再额外要求不存在的第二位人工审批者。未纳入生效规范的操作仍按原门禁执行。实际审批与风险接受须由 Owner 作出，不由实现者代签。

| 操作类别 | 拟议授权方式 | 必须保留的技术控制 |
|---|---|---|
| S：源码审查与集成（包含默认关闭的 MCP 功能、测试及文档） | Owner 明确批准精确 PR/HEAD 和目标分支，使用正常 GitHub 受保护分支合并；不以尚未执行的现场 OAuth UAT 代替源码验收 | 当前主线绑定、完整 required checks、无未解决审查意见、变更范围核对、非强制合并、合并后 CI；生产发布锁不变。与旧 B2 的 main merge 限制存在冲突时，须先经正式规范变更明确适用范围，不能由执行者自行解释豁免。 |
| T：非生产 MCP/OAuth/路由/配置/数据库变更 | 由 Owner 通过可信 GitHub 身份批准精确目标、操作、时间窗、范围及恢复计划；按生效的固定用途门禁执行 | 真正的当前环境证据、恢复验证、隔离、最小权限、有效期与防重放、失败关闭、回退及审计；不得制造旧 B2 独立签名。 |
| P：生产 MCP 激活及发布 | 单独的生产变更决策与现有发布审批；本提案不启用生产执行路径、不解除 publication hold | 保留原生产安全要求及审批；需另行正式审查生产适用细则后才能改变现有机制。 |
| D：用户数据授权 | 实际数据主体通过 OAuth/PRP consent 批准、缩权或撤销；Owner 的治理批准不替代他人的真实 consent | 验证签名、issuer/audience、owner 绑定、scope、跨 owner 隔离及即时撤销。 |

实施顺序：先审查并明确 S 类正式生效范围（#533 源码交付）；T 类以 #552 为首个严格限定实例，必须先完成可信控制器与证据门禁；P 类保持现状。对 #149/#170 等其他 MCP 任务复用同一分类原则，但不得复用 #533 的精确批准、测试账号、凭据或现场执行回执。S/T/P/D 的批准互不继承。

## 2. 固定目标（本次限定，不作为通用执行入口）

| 对象 | 精确约束 |
|---|---|
| 仓库 | micor-cjj-spec/matrix-prp / ID 1261866723；Owner ID 123868412 |
| 候选 | #533 HEAD c89783f1c997d61e625d61bae5e9425b05f23933 |
| 后端 image config | sha256:73dcf77f636821771628ab85ff6f7a97b8a329a142bcc3ca3952eee781c4493e |
| 网关 image config | sha256:639ab5518d60d6d9e4d75f9f515d206e70faf86215af1cd635532b9f59c05bae |
| 入口 | https://prp-test.micor.top/api/mcp；issuer https://auth-test.micor.top/realms/prp-mcp |
| 路由 | /etc/nginx/conf.d/prp-mcp-test.conf；原始 bb7b269746a24eb48d384241746cce0dbc931229c246e5a1e83bca864f3a1cc8；候选 cff0cd74d5a486f1f7a968f51b994b4dde7d490915d64146bc97dbfe5fed5097 |
| 独立 V30 数据库 | matrix_prp_mcp218_533；25330 仅 loopback；合成 owner 2,3（禁止作为 V31 ID 使用） |
| OAuth | 官方 Client https://chatgpt.com/oauth/client.json；新增 optional scopes prp.reviews.read、prp.video.read；原有 11 PRP scopes 保留 |
| 禁止事项 | 生产变更；修改原有个人授权；共享 V31 数据库写入；扩大公开路由；生产密钥、真实 token、凭证写入 GitHub；关闭发布锁；借远程执行通道绕过审批 |

## 3. 候选门禁及证据来源

U0：Owner 变更授权已记录。U1/U2：技术证据已准备，但最终可信校验与适用控制器未完成。U3/U4/U5：NOT_RUN。所有门禁以真实运行证据为准。

* U1 路由与制品：核对 exact HEAD、CI、保全制品 config IDs 和归档校验、原始/候选 Nginx SHA；全量 rendered diff 仅 44 处预定代理端口变更；独立命名空间语法通过。仍须验证 Host/SNI/Authority、raw URI、HTTP/2、IPv6、非授权及错误路由不进入上游，真实正向连通；现有静态验证不替代此步骤。确认当前环境无冲突专项操作及其他用户使用风险。
* U2 恢复：实际目标的 PostgreSQL dump、SHA、全部表内容指纹、client/scope/mapper/policy 及公钥一致性，原有登录状态和授权保护；独立恢复验证与当前 snapshot 绑定。时间距变更不超过 3600 秒，过期必须在已批准窗口重新生成；只做一次满足新鲜度的必要验证。技术恢复成功不自动签发审批。
* U3 执行：经正式批准并受保护的固定用途控制器；默认禁用，不接受任意命令、路径、URL、owner ID、scope 或目标。执行前通过可信 GitHub Owner 身份、准确请求内容、唯一 nonce、时限、未撤销状态、源提交和独立机器验收回执绑定，重复校验。拒绝仅提供聊天文本、手写 PASS、普通 CLI 传参或自报审批的授权方式。控制器、证据验证及负例测试先单独审查，不修改旧 B2 validator，不写旧回执。执行资格必须明确来自新生效的非生产政策；未生效时原 NO-GO 继续有效。
* U4 真实验收：串行协调 #149；固定测试入口的临时切换影响整个共享测试应用，必须预先批准窗口。先配置自动回退（进程失败、超时或操作者中断时仍能恢复），保留 V31 和原配置，V30 仅合成 A/B 可用新增只读能力；write/AI OFF。真实 ChatGPT 授权及 PRP owner consent 必须由实际客户端/用户完成。三个只读工具 prp_reviews_list、prp_video_folders、prp_video_progress 均须验证 A/B 自身结果、对方数据不可见/外部 folder ID 拒绝、字段投影、数量上限，实际撤销即时生效；使用受审的 token 见证方式，禁止导出、截获或重放第三方凭证到不受信系统。
* U5 回退及结项：到期/失败/完成均恢复原 route 和 scope 配置，撤销临时合成授权，候选功能 OFF，检查 V31 及原有 connector，记录完整恢复。实际回退失败须保留阻塞并告警，不得标记完成。最终合并按项目正式分支、独立 CI 与审批规则办理，不解除 publication-hold.json。

## 4. 控制器激活之前的必要条件

1. 本政策提案按正式治理变更审查，并明确批准单人治理剩余风险及适用范围。单人 Owner 治理正式生效后按其明确适用范围执行，不再将第二位独立人工审批作为该范围内的必需输入；仍须取得可验证的机器证据及真实 Owner 决策。未生效前原门禁不变。两个使用相同 GitHub Owner 身份的 ChatGPT 会话不是两个独立审批人。
2. 固定目标的控制器/验收记录格式需实现并经过审查；可信机器签名或受保护执行上下文的证据必须独立于执行请求，禁止执行者自填通过结论。只接受当前真实证据，拒绝过期、错误 SHA、其他主机、其他环境、重复 nonce、错误 Owner、缺少撤销证据、生产路径、旧回执冒充及并发冲突。控制器必须默认 NO-GO、失败关闭、自动回退。
3. 所有否定用例、恢复失败及超时用例均要有可检查的测试结果。候选源码、测试及审批均不授予实际运行权限；正式激活需要准确版本及明确变更授权。不存在已验证控制器则保持 BLOCKED，不执行共享变更。
4. 原历史 B2 路径在新政策正式生效前仍有效，且任何时候不得伪造两份旧回执。正式治理变更须逐条列明适用范围、冲突条款与生效顺序；不得改弱 main 保护、生产发布锁或扩大自动化执行权限。其他 MCP 目标采用同一治理原则，但必须有独立的准确目标和真实证据。

## 5. 现有证据（复用，不再重复基础准备）

- [精确候选运行与回退](https://github.com/micor-cjj-spec/matrix-prp/pull/533#issuecomment-7653923664)
- [当前 Keycloak 技术恢复](https://github.com/micor-cjj-spec/matrix-prp/pull/533#issuecomment-7654076698)；当时 dump SHA e179c2a7a94329368955560c969998810e99f1d67a0557fd8a89527de1f04abc，101 表/15 client；不声称已独立签发或全部表内容指纹已验。
- [两 Scope 独立 clone 演练](https://github.com/micor-cjj-spec/matrix-prp/pull/533#issuecomment-7654194052)
- [现场基线](https://github.com/micor-cjj-spec/matrix-prp/pull/533#issuecomment-7654378506)；[候选静态验证](https://github.com/micor-cjj-spec/matrix-prp/pull/533#issuecomment-7654456922)
- [两合成普通账号](https://github.com/micor-cjj-spec/matrix-prp/pull/533#issuecomment-7654711819)
- [#149 现有 V31 身份关联](https://github.com/micor-cjj-spec/matrix-prp/issues/149#issuecomment-7654722417)；一份现有 grant，不证明第二 owner 或实际 incoming token。
- [Owner scope approval](https://github.com/micor-cjj-spec/matrix-prp/pull/533#issuecomment-7654948983)；[当前目标审核流程](https://github.com/micor-cjj-spec/matrix-prp/pull/533#issuecomment-7654993882)

本 PR 已包含审核辅助模块及离线测试，均为 review-only；本次扩展仅修改治理提案文档，不改变现行策略，不激活控制器，不增加远程执行权限，不修改 #533 精确 HEAD。
