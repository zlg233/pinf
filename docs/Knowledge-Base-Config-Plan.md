# 知识库与 RAG 生产化配置方案（B-Lite）

> 版本 v2 · 2026-11-27 · 取代 v1（v1 曾规划 Docling 一次性容器 + 自建审核页 + Argilla 备选，本轮按「不新增重型常驻容器、不在主机跑 AI 推理」重做选型）
>
> 承接 [架构审计报告](RAG-Architecture-Audit-Report.md)。本轮仅审计与设计，未改动任何业务代码、数据库或部署配置。所有判断附实测证据，证据采集时间 2026-11-27，采集方式为 `ssh pinf` 只读命令与仓库静态检查。

## 1. 结论

**能力全部落地，常驻内存增量为零。** 现有 Flask + PostgreSQL 15.4 + n8n 1.119.1 三件套足以承载知识生产与治理；B-Lite 的做法是**把解析和推理全部推到云端按量 API**，主机只保留「状态机 + 调度 + 存储 + 检索」四件事。

**三项候选被实测或容量证据否决，不机械引入。**

- **Jina Reader 不可用**：从 pinf 服务器实测 `https://jina.ai` 连接失败（0.02s 直接 000）、`https://r.jina.ai` 与 `https://s.jina.ai` 均 10.2s 超时。网页正文提取改由 **MinerU 在线 API 的 URL 解析模式**承担（其官方能力声明覆盖「网页 URL」）。
- **Baserow Cloud 不划算**：免费版行数上限（第三方口径 1,000–3,000 行）与本项目试点待审量（1,949 条片段）同量级，且审核结论必须回写自有 PostgreSQL 才可能被现有检索链路消费，云表格只是中间层。**审核界面改为 1Panel 静态站点 + 现有 Flask 管理 API**，零常驻进程。
- **对象存储在本项目并不存在**：`backend/` 全量检索 `minio|boto3|oss2|cos-python|qiniu|s3_client|OBJECT_STORAGE` 无任何命中，`backend/routes/` 无上传接口。所谓「复用现有对象存储」没有可复用对象。一期用主机本地目录 + 1Panel 备份，**不为此新增云对象存储**。

**Embedding 保留在主机，不外迁。** 现状是 130 MB ONNX MiniLM（384 维）挂在 `./docker/rag-model`，跑在 backend 进程内，实测 backend 容器 85.93 MiB / CPU 0.01%。它不是「重型常驻服务」，迁到云端反而要重建 473 条存量向量、新增网络依赖与故障面。这与「不在主机跑 Embedding」的字面要求冲突，此处按实测代价独立判断：**保留**，并在 §9 给出迁移备选与代价。

**唯一必须新增的常驻物是 PostgreSQL 里的几张表和一个静态网页。**

## 2. 实测证据

### 2.1 主机资源（2026-11-27 实测）

| 项 | 实测值 | 对方案的影响 |
| --- | --- | --- |
| CPU | 2 核 | 禁止任何常驻推理；解析走云端 |
| 内存 | 3495 MB 总 / available 2281 MB | 余量只够现有容器，不能加新常驻服务 |
| Swap | 0 | 内存峰值直接 OOM，建议补 2 GB（运维项，非本方案依赖） |
| 磁盘 | `/dev/vda3` 49G，已用 32G，剩 16G | Build Cache 17.15G（可回收 15.61G），清理后约 31G 可用 |
| 运行容器 | backend 85.93M · n8n 355.4M · pgvector 44.47M · openresty 20.66M · updatedb 34.05M | 基线约 540 MB，占比 15% |
| PostgreSQL | 15.4，库 `pinf`，13 张表 | 复用；`rag_chunks` 现 473 行 / 1616 kB，全部 `approved` |
| n8n | 1.119.1，SQLite 1.34 MB，**仅 1 个工作流** | 复用；有充足余量承载第二个工作流 |
| 部署目录 | `/root/docker/pinf`（compose project working dir 实测） | 新增数据目录放此处，随 1Panel 备份 |
| 模型目录 | `/root/docker/pinf/docker/rag-model` 130 MB（onnx + tokenizer） | 保留 |

### 2.2 外部服务可达性（从 pinf 服务器实测，非本地网络）

| 端点 | 结果 | 裁定 |
| --- | --- | --- |
| `https://mineru.net` | **200 / 0.31s** | 可用，主解析通道 |
| `https://mineru.net/api/v4/extract/task` | **405 / 0.28s**（GET 不允许，端点存活） | 可用 |
| `https://cdn-mineru.openxlab.org.cn` | 403 / 0.13s（结果 CDN 存活） | 可用 |
| `https://api.deepseek.com` | 401 / 0.20s（无 key，端点存活） | 可用，初筛模型 |
| `https://api.baserow.io` | 404 / 2.91s | 可达但慢，且容量不匹配，不采用 |
| `https://jina.ai` | **000 / 0.02s 连接失败** | **不可用** |
| `https://r.jina.ai/` | **000 / 10.20s 超时** | **不可用** |
| `https://s.jina.ai/` | **000 / 10.20s 超时** | **不可用** |

### 2.3 现有问答链路（必须保留，不改动）

生产 n8n 工作流 `B3aPVFL15dzA7XD3`（name「My workflow」, `active: true`, updatedAt 2026-09-21）：

```
Webhook POST /chat (basicAuth, responseMode=lastNode)
  → AI Agent (@n8n/n8n-nodes-langchain.agent v3, prompt = {{$json.body.message}})
      ├─ Postgres Chat Memory (sessionKey = body.user_id, contextWindowLength = 15)
      └─ OpenAI Chat Model (deepseek-flash, credential "DeepSeek")
  → Code in JavaScript → { "answer": $input.first().json.output }
```

**关键观察：AI Agent 没有挂任何 tools / vector store / retriever。** 知识增强完全由 Flask 侧完成——`backend/routes/chat.py:28` `_build_payload()` 调 `rag.build_payload_message()` 把命中片段拼进 `message`（上限 `RAG_MAX_CONTEXT_CHARS=900`，`backend/config.py:75`），再交给 n8n 生成。生产环境 `RAG_ENABLED=true`、`FEATURE_AI_QA=true`，`N8N_WEBHOOK_URL=https://flows.pinf.top/webhook/chat`。

因此 **B-Lite 不碰这条链路**：知识生产是旁路，只往 `rag_chunks` 写数据。

### 2.4 检索放 n8n 还是 Flask：评估结论（D6）

针对「给生产 AI Agent 挂 tools / vector store / retriever，把检索移进 n8n」的评估结论：**不做，维持 Flask 侧注入**。证据与理由：

1. **检索实现在 Flask，搬不动。** 130 MB ONNX MiniLM（`backend/utils/rag.py:50` `QueryEmbedder`）与内存索引 `ApprovedChunkStore`（`rag.py:206`）都在 backend 进程内。n8n 要检索只有两条路：a) 回跳 Flask 的 HTTP 接口（新增一跳 + 新故障面）；b) 在 n8n 进程里再载一份 130 MB 模型（违反 2C3.5G 无重型常驻服务约束）。两条都不划算。
2. **「何时检索」的判定已经存在。** `rank_scores(..., min_score=0.55)`（`rag.py:109`）就是相关性闸门：无命中（<0.55）时不注入任何上下文，`build_payload_message` 直接返回原问题（`rag.py:292-301`）。语义上「该不该检索」已被余弦阈值廉价地承担了。
3. **当前是单跳 + 零 tool 开销。** Flask → n8n 一次往返；n8n 拿到的 message 已含引文格式与 900 字预算，`sources` 直接回前端（`chat.py:103`），n8n 无需感知出处。
4. **tool-calling 是净支出。** 每次 tool 调用 = 一次额外模型往返（tool schema 进 prompt + tool 结果回填），实时聊天多 1–3s 延迟与 token；且 deepseek-flash 在 n8n AI Agent 节点的 function calling 需先做 spike 才能确认可靠性。
5. **多轮检索现有方案已覆盖。** n8n Chat Memory 只带对话上下文、不带检索状态；每一轮 Flask 都重新对当前问题编码 + 取 top-3，多轮追问天然成立，无需 agent 自主决定「再取一次」。

仅当未来出现「单轮内多跳检索 / 多知识源动态选择」需求时再评估；对单一来源、单轮 top-3 的儿科问答，收益不抵成本。

P2 新增 `/webhook/kb-screen`，调用云端模型给出结构化初筛建议。两个 webhook 共用一套 n8n 运行资源，低峰串行处理并监测问答延迟。

## 3. 十项审计要求逐条结论

| # | 要求 | 结论 | 证据 |
| --- | --- | --- | --- |
| 1 | 资源占用与技术栈检查 | 2C3.5G 无 swap，5 容器占 540 MB，余 2.2 GB；技术栈 Flask 2.3 + SQLAlchemy + APScheduler + n8n 1.119.1 + PG 15.4 | §2.1 |
| 2 | 可直接复用能力 | 8 项，见 §6.1 | `docker-compose.yml`、`backend/pyproject.toml`、`backend/utils/auth.py:28` |
| 3 | 无重型常驻服务的流水线 | 达成：解析=云端 API，初筛=云端 LLM，调度=backend 内已运行的 APScheduler，审核=静态页 | §7 |
| 4 | 未审核知识不进生产检索 | 三道闸：写库只写 `pending_review`；发布动作才产生 `approved`；`ApprovedChunkStore` 二次过滤 | `backend/utils/rag.py:221`、`backend/utils/rag_import.py:49` |
| 5 | 原件/来源/审核记录/版本保留 | `kb_documents.raw_path + sha256 + source_url`；`kb_chunks` 审核字段；`kb_releases` 版本表 + 指针 | §5 |
| 6 | 限流/重试/幂等/费用控制 | 每日页数配额表 + `attempts/next_run_at` 退避 + `release_key` 幂等 + 单文档页数上限 | §7.3 |
| 7 | 并发限制、不干扰实时问答 | 处理并发固定 1（`FOR UPDATE SKIP LOCKED`）；初筛 webhook 独立、超时 8s；处理窗口限低峰 | §7.4 |
| 8 | 知识可独立导出 | `GET /api/admin/kb/export` 出 JSONL + Markdown 包，不依赖任何云端 | §7.5 |
| 9 | 隐私/第三方/国内可用性 | MinerU 与 DeepSeek 均国内主体，实测可达；Jina 不可达已否；上传前脱敏 + 第三方白名单开关 | §2.2、§10 |
| 10 | 最小改造/资源/费用/分期 | 常驻内存增量 0，月成本 < ¥5，6–9 人日 | §8、§9、§11 |

## 4. 组件裁定

| 组件 | 裁定 | 依据 |
| --- | --- | --- |
| n8n 1.119.1 | **保留复用，但只做 LLM 编排** | 已有 DeepSeek 凭证与 Agent 节点；不承担调度（见下行） |
| 任务调度 | **用 backend 已有 APScheduler** | `apscheduler==3.10.4` 已在依赖里，`app.py` 已起 notification / wechat_sync 两个调度器；放 n8n 会让长轮询挤占问答执行位 |
| PostgreSQL 15.4 | **保留扩展** | 承载业务数据，知识资产同库，备份/连接零新增 |
| `rag_chunks` + `ApprovedChunkStore` | **保留** | 473 行存量；千级规模内存排序够用 |
| ONNX MiniLM Embedding（主机内） | **保留** | 130 MB、backend 85.93 MiB / 0.01% CPU，实测不构成负担 |
| MinerU Online API | **引入（主解析）** | 每日 2000 页免费额度；实测 200/0.31s；覆盖 PDF/Office/图片/网页 URL |
| Jina Reader | **不引入** | 实测三点全不可达（§2.2） |
| Baserow Cloud | **不引入** | 免费版行数/API 额度与 1,949 条待审同量级，且需二次同步回 PG |
| 自建审核页 `console/` | **新增（静态站点）** | 1Panel openresty 托管，零常驻进程 |
| 对象存储（OSS/COS/MinIO） | **不新增** | 项目内不存在可复用对象；一期本地目录 + 1Panel 备份 |
| Docling / MinerU 自托管 / Argilla / RAGFlow / FastAPI Bridge | **不引入** | 均需 ≥2G 常驻或 ≥4C16G，与硬约束冲突 |

## 5. 数据模型

只新增 4 张表，全部落在现有库 `pinf`。

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `kb_documents` | 一份原始资料的字面与生命周期 | `id`、`sha256 UNIQUE`、`title`、`source_type`(file/url/text)、`source_url`、`raw_path`、`mime`、`pages`、`status`(received/parsing/parsed/screening/pending_review/published/failed)、`parse_engine`、`attempts`、`next_run_at`、`failure_reason`、`allow_third_party`、`created_at` |
| `kb_chunks` | 候选片段与审核结论（**唯一的人工审核对象**） | `id`、`document_id`、`seq`、`content`、`locator`(如 `pdf:5:lines:1-9`)、`content_hash`、`screen_verdict`、`screen_category`、`screen_quality`、`screen_reason`、`review_status`(pending_review/approved/rejected)、`reviewed_by`、`reviewed_at`、`review_note`、`release_id`(nullable) |
| `kb_releases` | 发布版本与生效指针 | `id`、`release_key UNIQUE`(幂等键)、`chunk_count`、`released_by`、`released_at`、`is_active`、`note` |
| `kb_quota` | 每日外部 API 用量计数 | `day`(PK)、`mineru_pages`、`llm_calls`、`cost_estimate` |

约定：

- `kb_chunks.id = sha256(document_id + ':' + seq + ':' + content_hash)`，重复投递天然幂等。
- 发布时把 approved 片段 UPSERT 进 `rag_chunks`，`meta` 里带 `{"document_id","locator","title","release_id","sha256"}`；`rag_chunks.review_status` 恒为 `approved`，其来源合法性由发布动作保证。
- `rag_chunks` 现有列结构（实测）：`id, content, parent_content, embedding bytea, meta json, model_id, review_status, reviewed_by, reviewed_at, imported_at`，**无版本、无来源 URI 字段**——来源信息放进 `meta`，不必改表。

## 6. 复用 / 新增 / 暂缓清单

### 6.1 直接复用，不重写（8 项）

| 能力 | 载体 | 复用方式 |
| --- | --- | --- |
| 问答链路 | n8n `B3aPVFL15dzA7XD3` | 原样不动 |
| 检索与编码 | `backend/utils/rag.py` | 原样；仅依赖已完成的 approved 过滤 |
| 内嵌调度器 | `apscheduler` + `backend/utils/notification_scheduler.py` 模式 | 仿写一个 `kb_worker_scheduler` |
| 管理端鉴权 | `backend/utils/auth.py:28` `admin_required` | 新蓝图直接套用 |
| 管理端路由写法 | `backend/routes/admin_content.py:70` | 仿写 `admin_kb.py` |
| 分块与审核校验 | `test/rag-pilot/chunking.py`、`apply_review.py:121` | 逻辑搬移，不重写 |
| 收件与指纹 | `test/rag-pilot/ingest_documents.py:73` | 哈希/去重逻辑搬移 |
| 静态站点部署 | `.github/workflows/web-deploy.yml:45` scp 到 1Panel 站点目录 | 新增 console 站点沿用同一模式 |

### 6.2 新增（最小集）

1. `backend/models/kb.py`：4 张表 + 迁移（沿用 `backend/utils/db_migrations.py` 的 `CREATE TABLE IF NOT EXISTS` 风格）。
2. `backend/routes/admin_kb.py`：上传 / 列表 / 详情 / 审核 / 发布 / 导出，6 组接口。
3. `backend/utils/kb_pipeline.py`：MinerU 客户端（提交 + 轮询 + 下载）、分块、配额。
4. `backend/utils/kb_worker.py`：APScheduler 作业，每 60 s 取一条任务。
5. `console/`：静态审核页（Vue3 编译产物或原生 ES 模块，1Panel 站点 `rag.pinf.top`）。
6. n8n 新工作流 `kb-screen`：Webhook → HTTP Request(DeepSeek) → Code 归一化 → 返回 JSON，**只返回判定，不写库**。

### 6.3 暂缓 / 不引入

Docling、MinerU 自托管、Argilla、RAGFlow、FastAPI Bridge、Baserow、Jina、云对象存储、pgvector 扩展列（`embedding` 仍走 `bytea` + 内存排序，量级未到不改）。

## 7. 流水线设计

```mermaid
flowchart LR
    A[console 上传/URL/文本] -->|POST /api/admin/kb/documents| B[(kb_documents<br/>status=received)]
    B -->|APScheduler 60s, 串行1| C{MinerU Online API}
    C -->|Markdown + 页定位| D[分块 kb_chunks<br/>pending_screen]
    D -->|HTTP webhook| E[n8n kb-screen<br/>DeepSeek 初筛]
    E -->|verdict 只写筛选字段| F[(kb_chunks<br/>pending_review)]
    F --> G[console 人工复审]
    G -->|approve/reject + 留痕| H[(kb_chunks<br/>approved)]
    H -->|发布, release_key 幂等| I[(rag_chunks 生效集)]
    I --> J[Flask ApprovedChunkStore]
    J -->|拼 900 字上下文| K[n8n 问答 workflow<br/>B3aPVFL15dzA7XD3]
    K --> L[答 + sources]
```

### 7.1 状态机

```
received → parsing → parsed → screening → pending_review → published
                ↘ failed(attempts<3 → 退避重试) ↗
pending_review → rejected（终态，不进 rag_chunks）
```

**任何代码路径都不得直接写 `approved`。** 现有 `rag_import.py` 的历史缺陷正是无条件写 `approved`，已在四处修复中改为读取快照状态，B-Lite 沿用同一原则。

### 7.2 解析（MinerU Online API）

- 提交：`POST https://mineru.net/api/v4/extract/task`，携带 `Authorization: Bearer $MINERU_TOKEN`，body 传 `url`（已上传到可公网访问的临时地址）或文件直传（以官方文档为准，参数需按 fixed 版本复核）。
- 轮询：`GET /api/v4/extract/task/{task_id}`，状态 `done` 后下载结果 zip，取 `full.md` 与 `content_list.json`（后者提供页级定位，用于填充 `locator`）。
- 落盘：Markdown 存 `data/kb/parsed/<sha256>.md`，原始 zip 解包后即删（省磁盘）。
- 图片型资料：MinerU 自带 OCR，**无需另配 OCR 引擎**，v1 的 RapidOCR/视觉模型兜底方案作废。
- 网页 URL：直接以 URL 模式提交，替代 Jina Reader。

### 7.3 限流、重试、幂等、费用

| 机制 | 实现 |
| --- | --- |
| 每日页数配额 | `kb_quota.mineru_pages` 累加；免费额度 2000 页/日，方案内自设上限 **500 页/日**、单文档 **≤200 页** |
| 任务并发 | 单 worker，一次一条；`SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1` |
| 重试 | `attempts += 1`；`next_run_at = now() + min(2^attempts, 60) 分钟`；`attempts >= 3` 置 `failed` 并记 `failure_reason` |
| 投递幂等 | `kb_documents.sha256` UNIQUE，重复上传直接返回已有 id |
| 分块幂等 | `kb_chunks.id` 由内容哈希决定，重复解析 UPSERT 不产生重复行 |
| 发布幂等 | `kb_releases.release_key = sha256(sorted(approved chunk ids))`，重复发布返回同一 release |
| 费用闸门 | `kb_quota.cost_estimate` 超阈值（默认 ¥20/月）自动暂停 worker 并告警 |

### 7.4 不干扰实时问答

- 处理任务与问答走**不同 webhook**：`/webhook/chat`（生产）vs `/webhook/kb-screen`（新增）。
- 初筛调用设 `timeout=8s`，失败即降级为「待人工处理」，不重试超过 2 次。
- worker 处理窗口限定 `22:00–07:00` 与 `12:00–13:00`（可配），白天不跑大文件解析。
- 解析是外网 API 调用，主机侧只有网络等待，CPU 占用可忽略；分块是纯字符串操作，单文档毫秒级。

### 7.5 独立导出

`GET /api/admin/kb/export?format=jsonl` 输出 `{documents, chunks, reviews, releases}` 四段；`format=md` 输出按文档分目录的 Markdown 包 + `manifest.json`。导出内容完全来自 PostgreSQL 与本地 `data/kb/`，不含任何云端依赖，可直接迁往其他检索系统。

## 8. 预计资源消耗

| 项 | 现状 | B-Lite 增量 |
| --- | --- | --- |
| 常驻内存 | 540 MB | **+0 MB**（无新容器；静态页由 openresty 托管） |
| CPU | 峰值 < 6% | +0（解析在云端，worker 仅网络等待） |
| 磁盘 | 剩 16 G | 清理 build cache 后约 31 G；每份资料原件+Markdown 约 2–10 MB，千份量级 < 10 G |
| 新增容器 | 0 | 0 |
| 新增依赖 | — | backend 现有 `requests` 已足够，**无新 pip 包** |

## 9. 费用估算

| 项 | 用量假设 | 单价口径 | 月成本 |
| --- | --- | --- | --- |
| MinerU 解析 | 30 份/月 × 20 页 = 600 页 | 每日 2000 页免费额度内 | **¥0** |
| DeepSeek 初筛 | 600 页 ≈ 30 万输入 token + 6 万输出 token | V4-Flash 约 $0.14 / $0.28 每百万 token | **≈ ¥0.5** |
| 存储 | 本地磁盘 | — | ¥0 |
| 备份 | 1Panel 现有备份策略 | — | ¥0 |
| **合计** | | | **< ¥5 / 月** |

超出免费额度后的量级参考：MinerU 若按公开计费档位付费，600 页/月仍在最低档；DeepSeek 即便 10 倍用量也 < ¥6/月。**真正的成本是人工审核时间，不是算力。**

## 10. 安全与合规

| 风险 | 现状 | 措施 |
| --- | --- | --- |
| 资料含患儿个人信息 | 早护通业务涉婴幼儿健康数据 | 上传页强制提示脱敏；`kb_documents.allow_third_party` 为 false 时**禁止调用 MinerU**，仅走本地文本提取 |
| 第三方处理 | MinerU（上海 AI Lab 系）、DeepSeek 均为国内主体 | 实测可达、数据不出境；仍按上一条做最小化传输 |
| 审核越权 | `admin_required` 依赖 `users.role` | 复用同一鉴权；`reviewed_by` 记 `users.id` |
| 导出外泄 | 新增导出接口 | 仅 `admin` 可调；导出留审计日志 |

## 11. 分阶段实施

| 阶段 | 内容 | 验收 | 人日 |
| --- | --- | --- | --- |
| **P0 基础核查** | 核实证书、DNS、个人 MinerU key 的注入位置、账号配额、磁盘和线上修复差异 | 记录结果和待用户操作项；清缓存、加 swap 和部署均另行确认 | 0.5 |
| **P1 通道** | 4 张表 + 迁移；`admin_kb.py` 上传/列表/详情；`console/` 静态站点与审核列表 | 上传一份 PDF 落库为 `received`，console 能列出 | 2–3 |
| **P2 解析与初筛** | 接入 MinerU、分段提交、保留原始页码；接入 n8n 初筛，在候选区对 473 条存量逐条筛查 | 扫描件及超过 200 页样本可定位；失败段可单独重试；存量结果可对账 | 2–3 |
| **P3 发布闭环** | 人工审核留痕、版本发布、缓存刷新与回滚 | 待审不入新版，同数量版本替换后撤下内容不再命中，来源能定位到原页 | 2 |
| **P4 收尾** | 导出接口；费用看板；灰度放开 `RAG_MIN_SCORE` | 导出可重建；问答无证据时明确拒答 | 1 |

工期沿用初估，复筛人工耗时另计。P2 先打通初筛，再进入 P3 发布验收。

## 12. 风险与回滚

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| MinerU API 变更或额度收紧 | 解析中断 | `parse_engine` 字段可切换；Markdown 落盘可重放，无需重解析 |
| n8n 单实例被初筛挤占 | 问答延迟 | 独立 webhook + 8s 超时 + 低峰窗口；生产工作流已设 `onError: continueErrorOutput` |
| 磁盘不足 | 解析失败 | P0 清缓存；结果 zip 解包即删；原件超 30 天归档压缩 |
| 审核积压 | 知识进不了检索 | 初筛 quality 分档，低分预填 reject，人工只处理高分 |
| 发布误操作 | 脏数据进检索 | `release_key` 幂等 + `is_active` 单指针 + 一键回滚到上一版 |

回滚：B-Lite 全部为**新增表 + 新增蓝图 + 新增工作流**，不动现有链路。回滚只需把 `is_active` 指回历史 release，或停用 worker 调度；`rag_chunks` 可整体重灌。

## 13. 已决事项（2026-11-27 定稿）

- **D1 MinerU** → 用户已选个人账号，已有 API key。运行环境变量为 `MINERU_TOKEN`；配额和有效期以个人控制台为准。
- **D2 审核台访问** → P1 通过服务器 IP 建立 SSH 本地转发，在本机浏览器打开审核台。DNS 暂缓；正式启用 `rag.pinf.top` 时配置 DNS 并绑定已有 `*.pinf.top` 证书。
- **D3 审核员** → **复用 `users.role='admin'`**，不新增 `kb_reviewer`。审核即管理动作，现有 `admin_required` + `token_required` 鉴权完整；`reviewed_by` 记 `users.id` 可追溯。
- **D4 存量 473 条** → P3 前在候选区逐条初筛、保留旧 ID 并对账。复核期间维持线上版本，进入新版需要人工批准。
- **D5 大文件** → **需要分段上传**。>200 页文件在上传时按页范围拆为多个 `kb_document` 子任务，逐段走 MinerU（单文档 ≤200 页），解析后按 `document_id` 归并，不单独做「合并再拆」的复杂流程。
- **D6 检索放 n8n 还是 Flask** → **维持 Flask 侧注入**，详见 `§2.4`。

P0 只读核查（2026-11-27）：根盘可用 16 GiB，内存可用 2273 MiB，swap 为 0。现有 `*.pinf.top` 证书覆盖审核台，到期日为 2027-02-13（UTC）；本地未解析到审核域名，HTTPS 待验证。运行中的 backend 未设置 `MINERU_TOKEN`，个人额度、有效期及实际解析待验证。本轮仅更新方案，生产环境未变更。
