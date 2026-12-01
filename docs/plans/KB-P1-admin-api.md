# P1 审核台接口评审稿

P1 的四张新表由 Flask 启动迁移创建。建表与登记迁移共用一个 PostgreSQL 事务。已登记的迁移在后续启动时跳过；存在同名但未登记的表时，启动报错并回滚，需核对结构后处理。独立 SQL 用于比对结构。既有 users.id 提供审核人身份，rag_chunks 继续供线上问答使用。

## 接口与权限

admin_kb 蓝图，前缀 /api/admin/kb，每个入口使用 backend/utils/auth.py 的 admin_required。它已校验 JWT 和数据库中当前用户角色；缺失或过期凭据返回 401，普通用户返回 403。分页沿用 admin_content 的 page、per_page（最多 50）及项目 status/message/data 响应结构。

| 方法和路径（相对蓝图） | 契约 |
| --- | --- |
| POST /documents | P1 接收 multipart PDF 文件、title、allow_third_party（默认 false）。流式限长、校验 PDF，按 SHA-256 命名并保存在站点根目录之外。相同字节返回已有文档 200，首建 201；过大 413，格式错误 415。数据库唯一约束处理并发重复。临时文件使用独立名称，原子落盘后再提交元数据，失败时仅清理本次临时文件，孤立原件按哈希对账。 |
| GET /documents | 按创建时间和 ID 倒序分页，返回 id、title、status、pages、created_at。 |
| GET /documents/{id} | 返回文档摘要、处理状态、片段数与来源入口。缺失 404。 |
| GET /documents/{id}/source | 经鉴权按数据库内的存储键读取原件。前端用带 JWT 的请求获取 PDF，再以临时对象 URL 跳至原始页码。 |
| GET /chunks | 默认 pending_review；支持 document_id 和 review_status。按 document_id、seq、id 稳定排序，返回候选正文、原文定位、初筛意见和审核记录。 |
| POST /chunks/{id}/review | JSON 字段 decision 为 approved 或 rejected，note 可选。服务端取 current_user.id 和数据库时间，一条条件 UPDATE 仅允许 pending_review 转终态。更新零行时区分 404 与 409；重复点击或两人抢审不覆盖先前结论。 |

审核只更新候选片段。页面审批成功显示审核人、时间并刷新队列；409 时重读当前记录。P1 以本地候选样本验收，生产存量 473 条在 P2 留副本复筛。文件接收与 P1 审核均无需 MinerU 密钥生效。

## 数据与版本取舍

候选 ID 按文档 ID、序号、正文哈希生成。审核后的正文、来源定位及结论在服务层冻结，修订正文生成新候选。为保留跨版本复用同一片段的能力，版本表以有序去重 ID 清单保存成员，替代总方案中的片段单值 release_id。P3 发布事务须验证所有成员存在且已人工批准，维护唯一生效版本，刷新检索缓存并用同条数的版本切换验证回滚。P1 的版本表和配额表预留为空。超过 200 页的分段在 P2 处理，定位保留原文页码。

## 实施与验收

1. 在隔离 PostgreSQL 15 建有 users(id integer primary key) 的空库运行脚本，确认四表、唯一生效版本、审核人外键和驳回理由约束；故意造成同名表错误后确认事务回滚。
2. 实现时验证管理员、普通用户、未登录三种身份；重复上传和并发审批；批准、驳回、查原文与跨页队列；审核前后线上 rag_chunks 行数与内容相同。
3. 生产入口为 `https://backend.pinf.top/rag/`：静态页随后端镜像发布（`backend/console` → `/app/console`），由 Flask 在 `/rag/` 下提供；`backend.pinf.top` 已是整站反代到 `127.0.0.1:5010`，因此无需改动 openresty 配置，也不占用其它站点目录。需要本机调试时按下方步骤建立隧道并启动同源预览。
4. 发布前单独确认迁移和服务重建。停用审核入口即可回退 P1 功能，保留已审核的数据。删除表或覆盖原件需另行确认。

### 本机浏览器验收

在项目根目录打开两个终端，分别保持以下进程运行。SSH 使用已配置的 pinf 身份，并显式以服务器 IP 为目的地。

```sh
ssh -N -o HostName=8.138.224.38 -o ExitOnForwardFailure=yes -L 127.0.0.1:18510:127.0.0.1:5010 pinf
```

```sh
node scripts/preview-kb-console.mjs
```

浏览器打开 http://127.0.0.1:18511/ 。静态资源来自本机工作区，/api/ 请求转发到隧道端口 18510。先访问同源 /api/health，再用管理员账号登录、上传测试 PDF、复传核对 ID、打开原件。新上传件应为 received；P2 接入前，审核操作使用隔离库预置的 pending_review 候选。退出后，在两个终端按 Ctrl+C 结束验收。生产验收须先发布配套后端和原件卷；备份时同时纳入数据库及 kb-originals 卷。
