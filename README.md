# Ticket Copilot — 企业级 AI 工单与知识库中台（FDE 交付项目）

面向 B 端技术支持与内部运维场景的轻量级 AI 工程后端服务：将杂乱的非结构化客户反馈自动清洗入库，结合 **RBAC 部门权限隔离知识库问答（RAG）** 与 **高风险写操作人工审批（Human-in-the-loop Agent）**，并附带**自动化 Evals 发布门禁**与 Docker 一键私有化部署方案。

---

## 核心架构与工程亮点

```text
客户自然语言 / 工单请求
         │
         ▼
  [ FastAPI + Pydantic v2 ]  ──► 参数校验 & 字符串清洗
         │
         ├──► 1. 智能工单提取 (ticket_service)
         │       └─ 剥离 Markdown 围栏 + Pydantic 二次安检 + 异常 Fallback 降级入库 (SQLite)
         │
         ├──► 2. 权限隔离 RAG (rag_service)
         │       └─ 从 kb_docs/ 加载 Markdown + 检索前 RBAC 硬过滤 + 零命中短路防幻觉拒答
         │
         └──► 3. 安全 Agent 工具流 (agent_service)
                 └─ 工具白名单 + 读写分离 + 写操作持久化至 pending_actions + 人工审批闭环
```

### 解决了哪些真实落地痛点？
1. **大模型输出不可控**：通过 `{...}` 边界切片 + `json.loads` + `ExtractedTicket.model_validate` 拦住越界字段与格式畸变；外部 API 超时或解析失败时自动降级为 `parse_mode="fallback"` 入库，保证**不崩溃、不丢工单**。
2. **企业知识库越权泄密**：拒绝仅依赖 Prompt 提示词防御，而是在索引检索打分之前依据 `kb_docs/manifest.json` 的 `allowed_roles` 执行**前置权限硬过滤（Pre-filtering）**，无权限或无命中直接短路拒答。
3. **Agent 误操作风险**：只读查询（`lookup_ticket`）直接放行；关闭工单等高风险写操作（`request_close_ticket`）仅生成持久化待审批单，必须经 `/agent/approve/{action_id}` 人工二次确认后才在同一事务内更新工单状态，并具备 400 防重复审批幂等保护。
4. **效果可量化验证**：内置 Golden 评测集与 Release Gate 脚本，覆盖提取准确率、越权零泄密校验（`security_leaks == 0`）和平均处理耗时。

---

## 目录结构

```text
ticket_copilot/
├── app/
│   ├── config.py              # 环境变量与动态配置
│   ├── db.py                  # SQLite 初始化与连接管理 (tickets & pending_actions)
│   ├── schemas.py             # Pydantic 数据契约
│   ├── llm_client.py          # OpenAI 兼容模型适配器（支持离线 Mock 与真模型切换）
│   ├── services/
│   │   ├── ticket_service.py  # 工单 CRUD + LLM 提取与 Fallback
│   │   ├── rag_service.py     # 文档切片 + RBAC 检索 + Grounded 问答
│   │   └── agent_service.py   # 工具白名单 + SQLite 持久化人工审批
│   └── main.py                # FastAPI 路由入口
├── kb_docs/                   # 企业 Markdown 文档与权限清单
├── evals/                     # 自动化评测集与发布门禁
├── tests/                     # 端到端接口测试 (unittest + TestClient)
├── Dockerfile
└── docker-compose.yml
```

---

## 快速开始

### 1. 本地运行（默认内置离线模拟模式，零成本启动）
```powershell
cd ticket_copilot
python -m uvicorn app.main:app --reload
```
打开浏览器访问交互式接口文档：`http://127.0.0.1:8000/docs`。  
若需接入真实大模型（DeepSeek / 通义千问 / OpenAI），复制 `.env.example` 为 `.env` 并填入 `OPENAI_API_KEY` 即可自动切换。

### 2. 运行自动化测试与 Evals 发布门禁
```powershell
cd ticket_copilot
python -m unittest tests/test_api.py -v
python -m evals.run_evals
```

### 3. Docker 一键部署（私有化交付）
```powershell
cd ticket_copilot
docker compose up --build -d
```

---

## 核心 API 列表

| 方法与路径 | 说明 |
| :--- | :--- |
| `GET /health` | 服务健康检查 |
| `POST /tickets` | 创建结构化工单 |
| `POST /tickets/from-text` | 自然语言吐槽自动提取工单（含 Fallback 兜底） |
| `GET /tickets` | 查询工单列表（支持 `?status=open\|closed`） |
| `GET /tickets/stats` | SQL `GROUP BY` 统计客户工单数 |
| `PATCH /tickets/{ticket_id}/close` | 手动关闭工单（含 404 检查） |
| `POST /rag/ask` | 带 RBAC 权限过滤的企业知识库问答 |
| `POST /agent/chat` | Agent 自然语言工具调度 |
| `POST /agent/approve/{action_id}` | 写操作人工审批确认（含 400 幂等保护） |
