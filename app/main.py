"""Ticket Copilot FastAPI 主入口：统一挂载健康检查、工单、RAG 与 Agent 路由。"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import init_db
from app.schemas import AgentChatRequest, AskRequest, RawTicketRequest, TicketCreate
from app.services import agent_service, rag_service, ticket_service


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """应用启动生命周期：初始化数据库表并加载企业知识库文档索引。"""
    init_db()
    rag_service.refresh_knowledge_index()
    yield


app = FastAPI(
    title="Ticket Copilot — 企业级 AI 工单与知识库中台",
    version="1.0.0",
    description="集成了结构化建单、自然语言提取(Fallback)、RBAC 知识库问答与人工审批 Agent 的 FDE 交付项目。",
    lifespan=lifespan,
)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


# --- 工单管理接口 ---
@app.post("/tickets", status_code=201)
def create_ticket(payload: TicketCreate) -> dict:
    return ticket_service.create_ticket(payload)


@app.post("/tickets/from-text", status_code=201)
def create_ticket_from_text(payload: RawTicketRequest) -> dict:
    return ticket_service.create_ticket_from_text(payload.raw_text)


@app.get("/tickets")
def list_tickets(status: str | None = None) -> list[dict]:
    return ticket_service.list_tickets(status=status)


@app.get("/tickets/stats")
def ticket_stats() -> dict[str, int]:
    return ticket_service.get_ticket_stats()


@app.patch("/tickets/{ticket_id}/close")
def close_ticket(ticket_id: int) -> dict:
    return ticket_service.close_ticket(ticket_id)


# --- Agent 接口 ---
@app.post("/agent/chat")
def agent_chat(payload: AgentChatRequest) -> dict:
    return agent_service.handle_agent_chat(payload.message)


# --- 知识库问答与 Agent 审批接口 ---
@app.post("/rag/ask")
def ask_knowledge_base(payload: AskRequest) -> dict:
    return rag_service.ask_knowledge_base(payload.question, payload.user_role)


@app.post("/agent/approve/{action_id}")
def approve_action(action_id: str) -> dict:
    return agent_service.approve_action(action_id)
