# 早护通知识库与 RAG 架构审计

审计基准为本地工作树，HEAD 为 `cb0e7b4`。部署工作流采用审计时工作树中的版本，该文件已有本地修改。历史试点结果按仓库记录引用。本轮未连接生产 n8n、数据库或容器。范围与交付结构遵循[审计指导书](RAG-Architecture-Audit-Codex.md#L208)。

## 1. 执行摘要

**适合渐进演进。** 现有小程序经 Flask 调用 n8n，Flask 已有检索注入点、ONNX 查询编码器和 PostgreSQL 片段表。独立试点已经实现收件、去重、保守解析、分块、待审快照和离线审核工具。建议沿用两条链路，在 Flask 与 PostgreSQL 中补齐知识治理和发布资格校验，在 n8n 中复用低频触发和任务轮询。首批只在隔离环境打通「受控收件 → 解析 → 可追溯候选」并固化问答基线，正式发布等人工审核和版本切换验收完成后再启用。见证据 E1、E3–E8。

**发布资格是最优先的改造。** 现有导入脚本会把传入记录直接写成 `approved`，检索加载器读取全表，现有表也缺少权威生效版本。审核真实性、同一知识的新旧版本切换、撤回与过期都需要独立验证。若线上已启用旧 RAG，先查清存量片段的审核来源和替换影响，再决定切换批次。见 E3–E5、待确认事项 C1–C2。

**最先限制扩大规模的是资料保真和适用范围。** 历史试点处理 13 份资料，其中 7 份部分进入待审、4 份阻断、2 份排除，生成 1,949 条待审片段，正式检索验收为 0 条。其中 1,554 条来自仍需对齐一手来源的汇编。首批聚焦少量一手、可定位的低风险资料，把复杂双栏、扫描件、表格和冲突版本纳入对照集。现有结果只支持复用流程与测试资产，临床问答质量须重新评估。见 E8、E10。

## 2. 现有架构

```mermaid
flowchart LR
    WX[微信小程序问答页] -->|JWT 同步 JSON| API[Flask 聊天蓝图]
    EXPO[App 和 Expo Web 问答入口] -->|同一 Chat API| API
    WX -->|历史查询和清空| API
    API --> CHAT[(PostgreSQL chat_messages)]
    API -->|RAG_ENABLED 与模型满足时| RET[Flask ONNX 查询编码和 NumPy 排序]
    RAG[(PostgreSQL rag_chunks BYTEA)] --> RET
    RET -->|命中时拼接证据文本| API
    RET -.->|无命中且开关打开| WEB[外部网页搜索]
    API -->|user_id 和 message| WH[n8n 聊天 Webhook]
    WH -.-> AG[线上 Agent 模型 工具 记忆和响应节点待确认]
    WH -->|期望 JSON answer| API
    MP[公众号发布接口] --> SYNC[Flask 定时同步和 HTML 归一化]
    SYNC --> ART[(PostgreSQL articles)]
    ADMIN[小程序内容管理] -->|管理员分类读写| ART
    FILE[试点本地 inbox] --> P[试点解析 清洗 分块和编码]
    N8N[仓库内停用的入库 n8n 模板] -->|提交任务和轮询| P
    P --> SQ[(试点文件和 SQLite 待审快照)]
    SQ --> EX[Excel 人工审核和批准快照]
    EX -.->|有手工导入 CLI 运行情况待确认| RAG
```

| 路径 | 现状和边界 |
| --- | --- |
| 用户问答 | 小程序通过功能开关显示入口，发送消息可带 `babyId` 和 `messageId`。Flask 验证 JWT 和宝宝归属，向 n8n 发 `user_id`、`message`，成功回传 `data.userMessage` 和 `data.aiMessage`。接口为同步 JSON，聊天历史在 Flask 按用户和可选宝宝读取及删除。缺少结构化引用和流式协议。清空仅证实删除 Flask 聊天记录，客户端发送的 `history` 未转发给 n8n，其记忆键和清理范围待确认。App 与 Expo Web 也使用 Chat API，仓库另有 Vue 下载站，发布状态待确认。见 E1–E3、E11。 |
| 资料入库模板 | 仓库导出含 `Manual Trigger` 和 `Schedule Trigger`，经 `Configuration → Submit job → Wait → Job status → Poll counter → Terminal status` 分流至成功、失败、汇总或超时。 `Poll budget` 限制最多 120 次，模板默认停用且执行超时配置为 900 秒，两个 HTTP 节点使用 Header Auth，导出未绑定凭证。该模板和在线聊天 Webhook 分属两条链路。见 E7。 |
| 部署声明 | Compose 定义 Flask、n8n、PostgreSQL，加入同一桥接网络并分别声明端口映射。n8n 和 PostgreSQL 有宿主机目录挂载，Flask 有 RAG 模型挂载。反代、真实网络暴露、版本、容器资源与备份恢复按 C1–C3 核实。仓库有 Nginx 和备份操作示例，Compose 未声明外部 n8n 数据库，只有用户目录挂载。见 E9。 |

## 3. 关键证据

### 已验证的仓库事实

| ID | 事实 | 证据 |
| --- | --- | --- |
| E1 | Flask 校验宝宝归属，将用户原话写入当前事务，再同步调用 n8n。失败提交 `failed` 消息并返回 502，成功保存 AI 消息。历史按用户和可选宝宝过滤。当前模型对 `messageId` 建普通索引，缺少请求级唯一约束。 | [聊天路由](../backend/routes/chat.py#L30) · [历史路由](../backend/routes/chat.py#L87) · [聊天模型](../backend/models/chat.py#L5) |
| E2 | n8n 客户端支持配置 Webhook、可选 Basic 认证和超时，默认超时 120 秒，传输异常会重试，HTTP/JSON 错误直接返回。当前小程序将发送结果作为两条消息渲染，失败更新本地消息状态。仓库保留历史 Webhook 设计。定向检查只找到独立试点的入库导出，当前聊天工作流待核验。 | [n8n 客户端](../backend/utils/n8n_client.py#L11) · [后端配置](../backend/config.py#L42) · [问答页](../wx_end/src/pages/qa/index.tsx#L152) · [聊天类型](../wx_end/src/types/chat.ts#L1) · [历史设计](plans/2026-03-11-n8n-chat-design.md#L5) |
| E3 | Flask 用本地 ONNX 生成 384 维查询向量。加载全表，归一化后用 NumPy 精确余弦排序，按行数和最大导入时间复用进程内缓存。代码未按审核、模型或生效版本筛选行。默认 RAG 关、Top K 为 3、相似度阈值 0.55、上下文上限 900 字符，联网回退默认关。路由只把证据拼进 `message`，丢弃检索命中列表。 | [编码器](../backend/utils/rag.py#L43) · [加载器](../backend/utils/rag.py#L206) · [检索及回退](../backend/utils/rag.py#L263) · [默认参数](../backend/config.py#L66) · [聊天载荷](../backend/routes/chat.py#L13) |
| E4 | ORM 用 `LargeBinary` 存储 float32 向量。迁移定义 `BYTEA` 和审核 CHECK，ORM 缺少相同 CHECK，且启动先 `db.create_all()` 再执行 `CREATE TABLE IF NOT EXISTS` 迁移。应从实际 DDL 确认约束，CHECK 即使存在也只能约束状态取值。 | [片段模型](../backend/models/rag_chunk.py#L6) · [迁移定义](../backend/utils/db_migrations.py#L19) · [启动顺序](../backend/app.py#L76) |
| E5 | 导入器检查文本和向量，映射部分来源元数据，将模型与审核字段从输入映射，写入时强制 `approved`。同 ID UPSERT 覆盖，`--prune` 会删除快照之外的片段，默认则保留旧行。 | [导入校验](../backend/utils/rag_import.py#L34) · [UPSERT](../backend/utils/rag_import.py#L87) · [CLI](../backend/utils/rag_import.py#L121) |
| E6 | Flask 管理端在 JWT 后检查库内 `users.role`。已有文章、视频分页列表和分类 PATCH，小程序已有管理入口及表单。公众号定时同步保留原 HTML 和归一化 HTML，并按来源标识更新。文章分类与公开展示状态不足以表达医学审核和发布版本。 | [鉴权](../backend/utils/auth.py#L28) · [管理蓝图](../backend/routes/admin_content.py#L70) · [管理页](../wx_end/src/pages/admin-content/index.tsx#L25) · [文章同步](../backend/utils/wechat_content_sync.py#L134) · [文章模型](../backend/models/content.py#L16) · [同步调度](../backend/utils/wechat_sync_scheduler.py#L10) |
| E7 | 入库模板只提交和轮询任务。试点 HTTP 服务用令牌、异步受理和单并发保护，任务状态写本地文件，重启将遗留任务置失败。可复用 API 语义和流程控制，数据库持久任务及可恢复执行待补。 | [入库工作流节点](../test/rag-pilot/n8n-ingestion-workflow.json#L5) · [工作流设置](../test/rag-pilot/n8n-ingestion-workflow.json#L403) · [任务服务](../test/rag-pilot/ingestion_service.py#L22) · [测试部署说明](../test/rag-pilot/library/DEPLOYMENT.md#L39) |
| E8 | 试点支持收件目录、ZIP 检查、哈希、规则分类、常见文本提取和保守 PDF 分栏。解析及模型版本进入处理指纹，未审内容进本地 SQLite 快照，以原子指针切换测试快照。Excel 审核校验通过字段、拒绝机器签名，仅复制批准行。AI 预审合并工具保留人工判定空白。 | [收件和解析](../test/rag-pilot/ingest_documents.py#L73) · [格式路由](../test/rag-pilot/ingest_documents.py#L449) · [入库指纹与快照](../test/rag-pilot/ingestion.py#L52) · [审核校验](../test/rag-pilot/apply_review.py#L121) · [批准快照](../test/rag-pilot/apply_review.py#L231) · [预审合并](../test/rag-pilot/merge_prescreen.py#L1) · [历史结果](../test/rag-pilot/library/REPORT.md#L12) |
| E9 | Compose 声明 n8n 和 PostgreSQL 镜像为 `latest`，声明主机端口映射和数据目录。Compose 含内嵌凭据配置。部署工作树版本从 `main` 快进合并，通过 CI 仅重建后端。数据库健康探针执行 `SELECT 1`，异常时 JSON 为 `degraded` 但 HTTP 仍为 200，`curl -f` 据此可能误判为健康。 | [Compose](../docker-compose.yml#L1) · [CI 部署](../.github/workflows/backend-deploy.yml#L51) · [健康检查](../backend/app.py#L89) · [Compose 探针](../docker-compose.yml#L11) · [协作纪律](../Agent.markdown#L5) |
| E10 | 现有检索单测覆盖编码、排序、预算、异常和联网回退。试点有解析、分块、审核回填和端到端样例，以及 Markdown 表格列数等质量检查。历史验证未覆盖生产发布一致性或新版临床问答质量。 | [检索测试](../backend/utils/tests/test_rag.py#L39) · [试点端到端样例](../test/rag-pilot/run_e2e.py#L11) · [解析结果校验](../test/rag-pilot/validate_markdown.py#L93) · [试点剩余问题](../test/rag-pilot/library/REPORT.md#L49) |
| E11 | App 与 Expo Web 共用 Expo 问答入口。App、小程序的通用请求客户端各有超时与重试。小程序功能开关控制入口，聊天路由自身未检查该开关。 | [Expo 问答](../app_end/app/%28tabs%29/qa.tsx#L261) · [Expo Web CI](../.github/workflows/web-deploy.yml#L29) · [Vue 下载站](../webend/src/App.vue#L182) · [App 请求客户端](../app_end/services/api/client.ts#L120) · [小程序请求客户端](../wx_end/src/services/api/client.ts#L65) · [功能设置](../backend/routes/settings.py#L7) · [发送路由](../backend/routes/chat.py#L30) |
| E12 | 公众号手动同步入口使用普通用户鉴权，执行写入。文章列表和详情直接读取业务文章表。现有归一化服务承担排版清理。 | [同步入口](../backend/routes/content.py#L173) · [文章查询](../backend/routes/content.py#L77) · [归一化](../backend/utils/article_normalizer.py#L189) |
| E13 | 本地 PR CI 草稿有后端用例、Compose 静态校验和 PR Gate。通用后端测试使用 SQLite 并跳过启动迁移。仓库 README 有反代、数据库导出和运维示例，定向检查缺少已生效的反代配置、恢复演练及告警证据。 | [工作树 PR CI](../.github/workflows/pr-ci.yml#L129) · [测试配置](../backend/conftest.py#L15) · [反代示例](../backend/README.md#L240) · [备份示例](../backend/README.md#L473) |

### 基于证据的推断

- PostgreSQL 已承载业务元数据，试点向量规模下可先以现有精确排序作为对照。仅 1,949 条 384 维 float32 向量的原始矩阵约 2.9 MiB，每进程实际占用还含文本、元数据、模型和刷新开销。用实测决定是否上原生 `vector`。依据 E3、E8、E9。
- 现有小程序管理页适合复用登录、列表和分类交互。带原文定位的长文审核需独立表单、预览和操作审计，其可用性应由真实审核人员验证。依据 E6、E8。
- 客户端重试与 Flask 到 n8n 的等待时间可能叠加，既有 `messageId` 索引没有去重语义。先记录调用与落库基线再确定调整范围。线上重试次数和流量影响待测。依据 E1、E2、E11。
- 公众号业务文章可作为可审核来源。现有同步路由权限、来源标识和正文隔离需要调整后才能自动接入知识链路。直接把候选写入文章表可能让其进入现有公开文章读取。依据 E6、E12。
- 来源归属与证据抽取质量优先于向量数量。相同哈希只能证明字节一致，不证明两项建议的适用人群、政策版本或来源权限一致。依据 E5、E8。

### 待确认的运行事实

线上 n8n 节点、凭证引用、记忆和日志策略，实际数据库 DDL 与数据分布，现用知识及模型版本、内部存储与备份能力，以第 12 节的脱敏证据为准。仓库内的历史部署文档记录了早期模型路径及人工部署操作，当前部署以提交、工作流和实际挂载为准。[历史 RAG 部署说明](deployment/rag.md#L13) · [部署工作流](../.github/workflows/backend-deploy.yml#L51)

## 4. 差距矩阵

| 目标能力 | 已有实现和证据 | 差距 | 处理 | 优先级 |
| --- | --- | --- | --- | --- |
| 文件接入及原文保存 | 试点 inbox、解包、目录与 SHA-256，公众号保留原 HTML。E6、E8 | 缺独立来源版本、授权状态和持久任务，现有聊天无需感知 | 复用试点校验，新增来源登记和存储适配 | 高 |
| 解析及结构化定位 | 试点 PDF、DOCX、Markdown、文本和质量报告。E8 | 扫描页、复杂表格、双栏、旧 DOC 存在人工处理需求 | 扩展标准接口，按样本选择专项解析 | 高 |
| 相关性、去重和候选筛选 | 分类、来源标记、哈希、规则分流、历史 AI 预审。E8 | 缺可追溯候选、适用条件和冲突队列 | 扩展规则，新增证据对齐与候选版本 | 高 |
| 人工审批 | JWT 管理员、管理列表及 Excel 审核。E6、E8 | 缺权威审核身份、版本并发控制、原文预览、退回和日志 | 扩展现有管理层，新增审核决定 | 高 |
| 发布及索引同步 | 手工快照导入和索引读取。E3–E5 | 缺权威版本、生效校验、任务幂等、撤回和回滚 | 新增发布任务和生效指针，替换正式导入契约 | 阻断上线 |
| 检索及引用 | 384 维精确排序、片段定位、文本注入。E1、E3、E5 | 缺过滤、结构化引用、命中/不可用区分、按场景评估 | 扩展现有 Flask 检索及响应 | 阻断上线 |
| 在线问答 | 小程序、JWT、Flask、n8n 和聊天表。E1–E3 | 幂等及外部失败契约有空隙，线上子流程待确认 | 保留主链路，单独验证受控发布下的改动 | 高 |
| 混合检索、重排、通用审核平台 | 当前检索精确余弦，管理与试点可复用。E3、E6、E8 | 缺引入这些能力所需的质量或规模证据 | 首轮无需引入，按评估触发 | 后续 |
| 备份、恢复与观测 | 数据目录、CI 和基础存活检查。E7、E9 | 缺知识链路对账、恢复演练证明及分项指标，健康探针可能漏报 DB 故障。E9、E13 | 扩展部署、告警和演练 | 正式发布前 |

## 5. 选型比较

| 决策 | 建议及代价 | 何时重新评估 |
| --- | --- | --- |
| 现有内容管理后台 / Argilla | **沿用现有 Flask 管理和小程序入口。** 共用 JWT、后台角色、列表和交互组件，新建知识审核页和受版本约束的接口。先用隔离 Excel 验证审核字段和流程。Argilla 可提供批量数据集审核视图，但要维护部署、账号、数据同步和决定映射，仍须把批准与发布权放回 Flask。FastAPI Bridge 随 Argilla 一起暂缓。E6、E8。 | 实际审核量与协作复杂度使现有页面无法达到实测单条审核时长或任务分派要求，再做双方案小样本比较。验证外部记录的身份、版本和人工决定可准确映射。 |
| 现有解析器 / Docling Serve / MinerU | **复用现有保守解析和质量门。** 文本与常规 PDF、DOCX 先跑现有工具，解析适配器统一返回单元、定位和问题。对扫描、复杂双栏及表格用同一批样本比较人工修复与固定版本 Docling，确认准确率、部署资源和延迟。若 Docling 对中文复杂版面仍达不到要求，再将 MinerU 用于特定队列。E8、E10。 | 掉页、错列、数值、单位或条件遗漏持续妨碍出审。旧 DOC 受控转换或人工换源，保留原件、衍生件及对应关系。禁用候选组件对外随机抓取和自动发布。 |
| 现有精确检索 / 原生 pgvector / RAGFlow | **保留 PostgreSQL 和 Flask 精确检索作为首个版本。** 优先改为只读取符合权威发布资格的片段，按真实查询评估。再比较 PostgreSQL `vector(384)` 精确距离和现有方案，确认数据库扩展版本和发布过滤，必要时加近似索引并验证带过滤召回。RAGFlow 会引入额外服务、索引同步和权限治理，留作有明确收益的候选。E3–E5、E9。 | 内存、刷新开销、并发或 P95 持续超预算时优先评估 pgvector。术语和罕见词召回不足可先小样本验证中文词法与融合。只有现有路线仍无法满足需求且资源、备份、过滤一致性和撤回语义达标时再评估 RAGFlow。 |
| PostgreSQL / 文件存储 | **沿用同一 PostgreSQL 实例。** 原文、解析产物以不可变文件保存，数据库保存内容哈希、对象键、状态和审计记录。先查有无经过验证的私有对象存储；无则选有持久挂载、权限和恢复演练的独立目录。大文件避免进入业务表及 n8n 执行日志。首期无需新数据库或自建对象存储集群。E6–E9。 | 多节点共享、备份时长或文件并发超出单目录能力时，切换到已运维的私有对象存储并校验哈希和权限。 |
| n8n / Flask 和单处理进程 | **保留聊天工作流，复用入库模板的触发和短轮询。** 原件、任务、审核和发布状态由 Flask 与 PostgreSQL 管理。先用同仓库 Python 处理进程复用解析逻辑，按需独立资源限额。规则和原文对齐先行，再根据质量基线决定是否用已有供应商做批量结构化提取。E2、E7–E9。 | 所有处理步骤具备可重放任务契约后再按吞吐增加并发。只有工作量和运维数据支持时才评估独立队列。 |

候选产品的版本、许可、接口及资源消耗未在部署环境中验证，实施时以固定版本的官方文档与样本测试确认。[候选组件参考](RAG-Architecture-Audit-Codex.md#L53)

## 6. 建议目标架构

```mermaid
flowchart LR
    A[复用 私有目录或现有对象存储] --> B[新增 Flask 来源登记和任务记录]
    W[复用 n8n 入库模板触发与轮询] --> B
    B --> P[改造 试点解析和规则筛选处理进程]
    P --> C[(新增 PostgreSQL 候选与原文定位)]
    C --> H[扩展 小程序管理员审核和原文预览]
    H --> V[(新增 PostgreSQL 不可变知识版本和审核决定)]
    V --> J[新增 PostgreSQL 发布任务和原子生效指针]
    J --> I[(扩展 现有向量片段表和模型标识)]
    WX[保留 小程序问答和历史] --> F[改造 Flask 兼容响应和证据路由]
    F --> R[改造 Flask 版本与权限过滤和精确排序]
    I --> R
    J --> R
    R --> F
    F --> N[保留 n8n 聊天生成链路]
    N --> F
```

生产读路径只访问当前已发布、有效、符合权限范围并与查询编码器匹配的版本。资料处理进程只写来源、解析产物和候选，审核人只做决定，发布进程负责向量准备和生效切换。首期 `WF-01`、`WF-02` 共用试点模板派生的一条触发流程，`WF-03` 在现有后台完成，`WF-04` 使用数据库发布任务。低并发时无需四套独立运行组件。

## 7. 具体改造清单

以下改造均属于实施计划。文件名和 API 路径中的「拟新增」为建议，阶段按第 10 节。

| 模块 | 现有落点 | 建议变更 |
| --- | --- | --- |
| 来源、解析和候选 | [试点接入](../test/rag-pilot/ingest_documents.py#L73) · [处理指纹](../test/rag-pilot/ingestion.py#L52) · [分块](../test/rag-pilot/chunking.py#L1) | **拟新增 `backend/utils/knowledge_ingestion.py`**。先抽取可复用的纯函数与质量规则，同时维护原试点入口。处理进程承担格式路由、可定位解析、规则筛选和批次恢复，成功解析后仍处于候选范围。 `backend/pyproject.toml` 和依赖锁按实际依赖更新，解析依赖仅装在处理镜像或配置中。 |
| 来源与治理模型 | [现有模型入口](../backend/models/__init__.py#L1) · [迁移执行器](../backend/utils/db_migrations.py#L175) | **拟新增 `backend/models/knowledge.py`**，分阶段引入来源及资料版本、处理任务、知识条目及版本、审核记录。P4 引入发布任务和每知识范围的生效指针。遵循 model、migration、`to_dict` 同步；对已有库显式添加并核验约束，迁移避免依赖 `CREATE TABLE IF NOT EXISTS` 补齐既有表。测试空库、旧库、重跑、锁与失败回滚。 |
| 公众号来源 | [同步入口](../backend/routes/content.py#L173) · [更新逻辑](../backend/utils/wechat_content_sync.py#L134) | 首批用已授权文件。公众号后续通过已同步文章的只读快照登记为候选，保留 `article` 标识、来源 URL、正文哈希及取样时间。若启用主动同步，先收口到管理员或任务身份，验证页数和重试上限、子文章稳定标识及失败恢复。继续使用独立候选表，保留现有文章发布路径。 |
| 管理和任务 API | [管理蓝图](../backend/routes/admin_content.py#L70) · [权限装饰器](../backend/utils/auth.py#L28) · [蓝图注册](../backend/app.py#L66) | **拟新增 `backend/routes/admin_knowledge.py`**，管理员路由 `POST /api/admin/knowledge/sources`、`GET /api/admin/knowledge/candidates`、`GET /api/admin/knowledge/candidates/{id}`、`POST /api/admin/knowledge/candidates/{id}/reviews`。发布阶段加 `POST /api/admin/knowledge/items/{id}/publication-jobs`。任务服务拟新增内网 `POST /api/internal/knowledge/ingestion-jobs`、`GET /api/internal/knowledge/ingestion-jobs/{id}`，仅接受受控收件区或已登记来源 ID。 |
| 审核界面 | [小程序管理页](../wx_end/src/pages/admin-content/index.tsx#L19) · [API 包装](../wx_end/src/services/api/admin-content.ts#L1) | **拟新增 `wx_end/src/pages/admin-knowledge/index.tsx`**，复用管理入口、分页、表单与反馈，按原文定位看证据，编辑后产生新版本。更新 [小程序路由配置](../wx_end/src/app.config.ts#L1)，后台单独校验审核权限。首批优先验证台账与审核工作量，P3 才上线审核界面。 |
| 正式发布和存量 | [片段模型](../backend/models/rag_chunk.py#L6) · [旧导入器](../backend/utils/rag_import.py#L87) | 扩展 `rag_chunks`，新增具备版本外键和 generation 的确定性片段标识。**拟新增 `backend/utils/knowledge_publication.py`**。在正式环境关停旧导入器写入口和全局 prune，保留离线只读检查。旧片段按来源、审核凭证、规范和模型验证后生成受治理版本，缺失链路的数据进隔离清单。 |
| 在线检索及回复 | [Flask 检索](../backend/utils/rag.py#L206) · [聊天路由](../backend/routes/chat.py#L13) · [消息模型](../backend/models/chat.py#L22) · [客户端类型](../wx_end/src/types/chat.ts#L1) | 增加范围、有效期和版本过滤、索引代际校验；为返回附加可选来源字段。既有历史记录保持可读。校验上游 `answer` 为非空字符串，错误信息由 Flask 统一映射。若开关承载灰度，在 API 层执行范围判定。基线复现重复调用时，按用户和客户端消息 ID 持久去重，并同 n8n 核实重放语义和总超时预算。拟在聊天模型增加可空的公开来源快照，`to_dict` 及历史读取随之升级。后台封装可归因的检索结果，按来源是否公开进行渲染。保持 n8n 载荷字段及答案协议兼容，只有获知线上真实工作流后才调整模型提示或添加证据键。 |
| n8n 流程 | [现有入库模板](../test/rag-pilot/n8n-ingestion-workflow.json#L5) · [聊天客户端](../backend/utils/n8n_client.py#L11) | **拟新增 `docs/workflows/knowledge-ingestion.json`**，由现有模板派生，固定环境 URL、使用 Credentials，停用模板导入，健全 `202/409`、任务丢失、超时和可观察终态。重复触发复用任务，状态写 PostgreSQL。线上聊天导出脱敏后再记录实际节点与兼容变更。 |
| CI 和部署 | [Compose](../docker-compose.yml#L1) · [Dockerfile](../backend/Dockerfile#L37) · [CI](../.github/workflows/backend-deploy.yml#L51) · [示例配置](../backend/.env.example#L1) | 按验证结果使用现有挂载方案或确认的对象存储，以独立任务进程运行重解析。生产部署按 PR 和 GitHub Actions 扩展至需要更新的服务、检查和回滚，现有 CI 只重建 backend。验证后固定镜像及 ONNX manifest、通过部署配置管理凭证、按生效反代拓扑调整端口绑定。将数据库就绪故障映射为 503 并避免回显异常；CI 用隔离 PostgreSQL 覆盖空库、升级与重复启动。仓库存在历史删视频表迁移，同时仍有视频模型，纳入空库启动结构验收。历史手工部署和删表步骤仅作历史证据。 [旧迁移](../backend/utils/db_migrations.py#L109) · [视频模型](../backend/models/video.py#L5) |

## 8. 接口与数据契约

原文定位、知识版本和审核决定由服务端生成或校验。ID 使用稳定的不透明值，业务时间使用带时区时间戳，期间用 `[validFrom, validUntil)` 表示，迁移旧资料时记录其日期语义和来源时区。空值代表未提供，正式发布必须满足该资料类型的必填项。

| 契约 | 拟采用字段及行为 |
| --- | --- |
| 资料输入 | `sourceId, sourceRevisionId, mediaType, sha256, sizeBytes, receivedAt, sourceType, sourceUrl, scopeId, sourceMetadata, objectKey`。原件不可变。内部任务接口只接收白名单收件区标识或已登记资料 ID，返回 `202 {jobId, statusUrl}`；同键同参数返回已有任务，同键异参 `409`。首期收件管理员通过受控目录投递，在线上传和通用 URL 接入后置。 |
| 解析输出 | `sourceRevisionId, parserId, parserVersion, processingFingerprint, artifactKey, artifactHash, units[], issues[]`。单元含 `unitId, text, unitHash, page, printedPage, section, offsets`，可加表格 row/column；保留段落上下文。质量问题带位置和严重度，阻断片区明确标识。 |
| 候选知识 | `knowledgeId, version, contentHash, title, content, category, population, careStage, conditions, exceptions, validFrom, validUntil, scopeId, riskLevel, flags, evidence[]`。证据含原文版本、单元、定位和原文片段。AI 建议附生成器与提示版本，逐项校验证据对齐，冲突进入待审。 |
| 审核结果 | `reviewId, knowledgeId, candidateVersion, reviewedVersion, reviewedHash, reviewerId, decision, reason, reviewedAt`。服务端按 JWT 记录身份和时间。支持通过、修改后通过、退回、拒绝。修改后通过在同一事务创建不可变新版本并绑定该版本的决定，其他编辑产生新的待审版本。并发用预期版本或 ETag 校验，过期提交 `409`。 |
| 发布事件 | `eventId, jobId, knowledgeId, version, scopeId, operation, expectedActiveVersion, generation, idempotencyKey, state, attempts, nextAttemptAt, traceId`。操作支持发布、撤回、恢复。首次发布幂等键绑定范围、知识、版本和操作；回滚及后续再次操作有各自稳定请求 ID，以目标版本和预期代际防迟到任务覆盖。 |
| 检索结果 | 内部 `status, generation, modelId, traceId, hits[]`。命中含 `knowledgeId, version, chunkId, score, excerpt, locator` 与可公开来源元数据。区分 `hit/no_evidence/unavailable/disabled`，模型和上下文预算都记录到可观察元数据。 |
| 聊天响应 | 保留 `POST /api/chat/send`、原请求字段与 `data.userMessage/aiMessage` 和失败契约。可选 `aiMessage.sources[]` 字段包含 `sourceId, title, url?, page?, section?, knowledgeVersion`。旧客户端能忽略可选字段，旧历史允许无引用。仅公开元数据可返回，约束模型引用到已验证的证据标识；纯检索命中仅可标为「参考资料」，答案实际使用的引文另经校验。 |

历史引用可以保留公开标题及版本快照用于追溯。撤回、授权变更或范围回收后停止返回失效链接与相关摘要，必要时将历史来源标为已撤回。私有对象键、审核人和内部定位信息仅在授权后台使用。

## 9. 一致性、版本和安全

| 场景 | 拟采用的处理 |
| --- | --- |
| 生命周期 | 资料版本 `received → parsing → parsed/partial/blocked/failed`；候选版本 `draft → pending_review → approved/returned/rejected`；发布任务 `pending → running → succeeded/retry_wait/failed`。生效指针单独维护，版本可处于未发布、已生效、已被替换、已撤回或已过期。退回或修订产生新版本，审核和发布事件保留历史。 |
| 重复处理 | 原始字节按存储权限范围和哈希复用，来源登记仍保留独立 URL、授权和版本。处理键由资料版本、解析与清洗配置版本生成，向量键额外绑定分块版本、文本哈希、模型及维度。相似文本只提示冲突，保留不同年份、对象和来源。 |
| 任务和失败恢复 | 事务创建持久任务，以租约及尝试序号领取，重启时可接手过期租约，迟到写入须校验尝试序号。暂态失败做有限退避，永久失败进人工队列，支持按任务回放。先校验原件和产物哈希再推进状态。n8n 轮询超时只结束编排等待，实际任务按查询接口继续跟踪。 |
| 发布 | 审核事务记录决定并可由独立发布请求创建持久任务。预生成并校验所有目标向量、模型、源证据与审核哈希，片段先写入独立的暂存关系或暂存产物，旧读取器无法读到。在同一个 PostgreSQL 事务锁定知识和业务范围，检查预期旧版本、授权和有效期，写入已验证的正式片段，原子更新生效指针与全局或范围内代际并完成任务。正式片段写入旧表前，先确保所有在线实例已停止使用旧全表读取路径。范围内每个知识项仅一个生效版本。准备或校验失败时旧版本仍生效。 |
| 读取一致性 | 以生效指针、版本审批、范围和当前时间为准筛选，再排序。首批可用一次数据库快照载入合格片段，先避免跨请求缓存。启用缓存后使用数据库发布代际和模型标识，查询时仍校验有效期，最终返回或发送到 n8n 前重查已选版本；若 generation 或资格变化，重新检索一次或降级。并发撤回后禁止新请求命中，已送交 n8n 的提示无法收回，生成返回时复核并拦截已失效证据的回复。 |
| 撤回与回滚 | 撤回事务清除或停用生效指针并增加代际，不等待向量物理删除。过期由查询时间条件即时排除。恢复时显式选择此前批准且仍授权、未过期的版本，重新验证向量与审核再切换。版本留存用于审计，派生片段按保留策略清理。回滚到旧应用版本前关闭受治理语料的在线检索，避免旧读取器访问已撤回内容。 |
| 权限和最小数据 | 沿用数据库角色校验，知识审核和发布各自校验动作权限与资料范围，受控机器凭证仅能提交及查询处理任务。阶段一只用具有明确再使用授权的共享资料，默认隔离私有资料。用户只接收允许访问的生效知识。临床或个人资料不进入试点语料和外部预审，发送 n8n 前过滤并限制日志内容，审核界面渲染按不可信输入处理。 |
| 文档、工具和网页 | 校验 MIME、文件大小、ZIP 条目及解压预算，解析进程资源受限且不依赖外网。解析文本及检索上下文视为数据，生成器和预审不拥有发布权限。当前联网回退首轮继续关闭，授权范围资料缺少证据或服务不可用时明确提示；普通问答可保留原 n8n 走法。若后续加入 URL 收件，对目标地址、重定向、网络边界及响应大小逐跳校验。 |
| 观测、备份和恢复 | 按 `traceId/jobId/sourceRevisionId/knowledgeId/version` 记录计数、耗时、队列、错误类型和代际变化，无需记录原文、提示、凭证或隐私。对账批准版本、生效指针、期望片段数和任务状态。备份权威 PostgreSQL 数据、原件和解析文件的清单及哈希，以及 n8n 数据和恢复所需的加密材料，受控保存。定期在隔离环境恢复，并从权威版本重建派生向量。 |

高风险建议和有冲突的来源进入人工复核范围，未建立合格复核流程前留在待审队列。审核与发布权可以由现有后台管理承载，首期即留存两类操作的独立审计记录。

## 10. 分阶段实施计划

优先级为阻断上线、高、后续；复杂度 S/M/L 表示相对改造和验证范围。新旧发布路径的切换与退回均按 CI 和开关控制，数据库采用向前兼容的新增迁移。

| ID | 阶段/优先级 | 依赖 | 涉及模块 | 产物 | 验收条件 | 复杂度 | 回滚方式 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| KB-00 | P0／高 | 审计获批 | 问答 API、n8n、DB、CI | 脱敏运行清单与原问答基线 | 复核当前生产功能开关、聊天拓扑、存量知识和实际 DDL，测试环境重放旧协议和关键业务路径 | M | 只读记录和隔离验证，无需应用回滚 |
| KB-11 | P1／高 | KB-00 最小证据与资料许可 | 试点收件、私有存储、资料和任务登记 | 原件台账、哈希、任务状态与首批样本 | 同一范围重复提交不重复创建任务，原件可恢复，隔离区与正式检索无写入关系 | M | 停用入口和任务进程，保留只读台账 |
| KB-12 | P1／高 | KB-11 | 试点解析、n8n 触发模板 | 受控异步解析、定位和质量报告 | 正常格式保留定位，复杂样本有明确分流，重复触发、超时和重启可追踪；模板先在测试环境停用导入再手动验证 | M | 停用模板并回退解析适配器版本 |
| KB-21 | P2／高 | KB-12 | 规则、证据校验、候选版本 | 待审核候选清单与冲突标记 | 候选有稳定 ID 和可复核原文；错位、缺证据及高风险进入人工队列；按来源和处理指纹可重放 | M | 停止候选任务，保留原件及审计 |
| KB-22 | P2／后续 | KB-21 与规则基线 | 结构化提取与预审 | 规则与 LLM 对照报告 | Schema 校验、拒绝自动批准；按精确率、覆盖率、人工修订成本决定是否启用 | M | 关闭模型提取，继续规则候选 |
| KB-31 | P3／高 | KB-21、审核责任确定 | Flask 权限、审核表、小程序后台 | 审核列表、预览、决定和版本记录 | 验证四种审核决定、修改新版本、并发冲突、越权阻断和历史溯源 | M | 隐藏审核入口，保留决定记录 |
| KB-32 | P3／阻断上线 | KB-00、KB-12 | CI、PostgreSQL、探针与备份 | 启动迁移和恢复验证记录 | 隔离 PostgreSQL 通过空库、旧库、重复启动；DB 故障令就绪探针失败；原件和索引可恢复 | M | 停用新服务，保留兼容 schema 和恢复记录 |
| KB-41 | P4／阻断上线 | KB-31、KB-32、DDL/存量核查 | 发布任务、版本指针、索引写入、旧导入器 | 可对账的正式检索数据源 | 审核版本绑定，部分准备不可见，重试幂等，新旧版本不混生效，撤回和过期即时过滤 | L | 暂停任务并冻结指针，关闭新版检索，必要时仅恢复仍合格的既有版本 |
| KB-42 | P4／阻断上线 | KB-41、聊天工作流兼容验证 | Flask RAG、聊天 API、n8n、小程序 | 有引用的影子回放及小流量发布方案 | 答案归因通过、权限隔离成功，旧 API 回归通过，不可用场景有明确降级 | L | 关闭新版入口；按经验证的原路径回退，避免旧读取器暴露治理语料 |
| KB-51 | P5／后续 | KB-42 质量、吞吐与成本数据 | 解析、检索、后台运维 | 指标改进及按需组件选型 | 每项改动能对照基线体现收益，具备回退和恢复能力 | M/L | 按开关切回基线流程，保留治理数据 |

**首批最小可执行任务为 KB-00、KB-11、KB-12 和 KB-21 的规则候选部分。** 从已授权来源抽取约 8–12 份，覆盖标准 PDF、DOCX 或文本、重复件、冲突版本、扫描与表格。选择至少一类有可复核原文的低风险场景跑通。把现有试点样本和后续 30–50 份代表性语料用于扩大评估，样本不足的分层单独标注。该批验收产物为原件哈希、处理状态、证据清单和可重复运行的测试结果。后台审核、生产索引与线上问答接入在其后进行。

## 11. 测试与验收

| 范围 | 基线与测试方法 | 验收标准 |
| --- | --- | --- |
| 现有问答 | 固定当前客户端类型、Flask 提交/历史/清空协议、n8n 请求和响应契约。用脱敏或合成病例回放普通问答、有无宝宝、无权访问、n8n 超时、非 JSON/空 answer、相同 messageId 重试和持久化失败。记录原有行为和改造预期。 | JWT、归属、HTTP 状态、历史展示和旧版客户端关键路径回归通过。明确当前 messageId 重试行为，避免在此轮改造扩大重复调用影响。 |
| 解析及筛选 | 通过原文标注页、表头、行列、单位、数值、条件、例外及适用范围。对应统计定位与字段准确率、通过率、候选精确率与覆盖率。并列记录阻断和人工修复量。 | 涉及医学关键数值、条件与人群的错误不得通过质量门。收件/解析失败按资料隔离，可重试并重现。 |
| 审核和治理 | 测试修改后通过、退回、拒绝、旧版本提交、多用户并发、敏感范围、过期、重复回调、发布中途失败、迟到任务、向量生成失败或模型不匹配、回滚和跨进程缓存失效。 | 测试集中待审、拒绝、撤回、过期和越权版本泄漏均为 0。生效指针、索引和审计可对账，恢复备份后可重建。 |
| 检索与引用 | 将带来源、知识版本、标准证据和适用范围的金标问题按标准问法、同义问法、冲突/过期、无证据、跨范围分层。对比旧链路及按批准资料检索的新链路；记录 Recall@K、正确引用率、事实准确率、无证据响应行为。检索命中需对齐到原文，由人工复核答案关键主张。 | 阶段 P0 固定样本、分母和阈值签字规则；P4 在隔离回放达标后方可灰度。严重医疗事实错误、无证据却声称有官方依据或泄露来源，任一验收样例出现即阻断该范围上线。 |
| 故障和资源 | 模拟 PostgreSQL 或 n8n 不可用、磁盘超限、处理进程重启、模型不可读、提示注入文件和额度错误。统计问答 P50/P95、超时、模型及向量内存、解析耗时、人工修改率、单条审核时长、每份处理成本。 | 资料处理故障不阻塞线上问答；知识库故障可区分并按路由降级。P95 和批处理资源预算在 P0 依原链路实测、容器容量及业务 SLA 设定，测试环境达到批准预算后灰度。 |

可将现有 `test_rag.py`、试点端到端样例和解析评估脚本作为起点。历史 37 项试点测试和 1,949 条向量是历史结果，本轮仅完成静态 Compose 校验及 4 项部署工作流断言，未运行应用回归、连接生产测量或给出性能目标数值。上线前依次完成固定样本基线、只读或隔离影子回放、限定范围上线、快速回退演练。自动门槛由测试记录验证，医学适用性和引文由指定审核人签核。[检索测试](../backend/utils/tests/test_rag.py#L39) · [试点问答样例](../test/rag-pilot/run_e2e.py#L11) · [历史试点结果](../test/rag-pilot/library/REPORT.md#L12)

## 12. 实施前待确认事项

| ID | 缺失信息与决策影响 | 最小补证方式 |
| --- | --- | --- |
| C1 | 线上 n8n 版本与聊天流程、Webhook 契约、Agent/模型、工具调用、记忆键和保留期。决定回退路径、用户隔离以及引用适配。 | 由运维提供聊天工作流脱敏导出，保留节点类型/名称、连接、跟业务有关的映射字段和凭证类型。移除真实凭证、完整生产样例、用户标识、固定执行数据和内部密钥。补充镜像 tag/digest、存储类型、加密材料的备份状态与执行日志保留设置，无需提供密钥。 |
| C2 | 真实表约束、`vector` 扩展、片段数量、模型与审阅字段分布、开关和挂载路径。决定旧片段隔离、迁移和回滚。 | 以批准的只读渠道提供 `rag_chunks` 列、索引和约束结构，片段按模型和审核状态的非敏感聚合，佐以少量可公开文档的审核凭证记录。仅汇报开关布尔值和模型 manifest 校验结果。 |
| C3 | 私有存储备份恢复、实际容器资源与网络访问边界，决定可复用数据目录、解析进程位置和上线前演练。 | 提供脱敏服务版本、端口与反代路径、卷类型、内存/磁盘预算、备份频率、恢复点/时间目标和最近恢复证明。只读检查 Compose 服务与运行摘要，无需导出环境变量、完整容器配置或数据库内容。 |
| C4 | 首批资料许可、权威来源、适用范围、审核责任人及需复核的医学条目。决定首个可发布范围和质量金标。 | 内容负责人在受控位置提供公共或获许可资料、来源地址与版本日期、审核角色和低风险问答样例。个人健康记录留在业务隔离边界。 |

假设首阶段只有同一组织管理的测试资料，候选与线上检索隔离，首批无需多租户管理工具、外部审核服务或线上 OCR。实际涉及多主体权限或存在敏感资料时，在 P3 前明确范围和相应约束。

**最终结论。** 保留小程序问答、Flask 鉴权和历史、n8n 聊天及编排、PostgreSQL、ONNX 编码和现有试点工具。必改候选和生产隔离、原文定位、人工审核与版本绑定、发布指针、撤回过滤和引用契约。暂缓 Argilla、FastAPI Bridge、Docling Serve、MinerU、RAGFlow、新对象存储集群和混合检索，按实测触发评估。第一阶段止于可追溯候选和现有问答基线，送审本报告后等待批准再实施。
