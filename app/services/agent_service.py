"""Agent 工具执行与 SQLite 持久化人工审批服务。"""

import uuid

from fastapi import HTTPException

from app.db import get_connection
from app.llm_client import plan_agent_action


def tool_lookup_ticket(ticket_id: int) -> dict:
    """【只读工具】从 SQLite tickets 表查询工单详情。"""
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if row is None:
            return {"found": False, "error": f"工单 {ticket_id} 不存在"}
        return {"found": True, "ticket": dict(row)}
    finally:
        conn.close()


def tool_request_close_ticket(ticket_id: int, reason: str) -> dict:
    """【写操作工具】在 pending_actions 表中持久化一条待人工审批动作（不直接关工单）。"""
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if row is None:
            return {"ok": False, "error": f"工单 {ticket_id} 不存在"}
        if row["status"] == "closed":
            return {"ok": False, "error": f"工单 {ticket_id} 已经是关闭状态"}

        action_id = f"act_{uuid.uuid4().hex[:8]}"
        conn.execute(
            """
            INSERT INTO pending_actions (action_id, action_type, ticket_id, reason, status)
            VALUES (?, 'close_ticket', ?, ?, 'pending')
            """,
            (action_id, ticket_id, reason),
        )
        conn.commit()
        return {
            "ok": True,
            "requires_approval": True,
            "action_id": action_id,
            "message": f"已提交关闭工单 {ticket_id} 的申请，请人工审批确认",
        }
    finally:
        conn.close()


def execute_tool_safely(tool_name: str, tool_args: dict) -> dict:
    """白名单工具执行器：严格校验参数类型，拦截未授权工具。"""
    if not isinstance(tool_args, dict):
        return {"ok": False, "error": "工具参数格式错误"}

    if tool_name == "lookup_ticket":
        ticket_id = tool_args.get("ticket_id")
        if not isinstance(ticket_id, int) or isinstance(ticket_id, bool):
            return {"ok": False, "error": "ticket_id 必须是整数"}
        return tool_lookup_ticket(ticket_id)

    if tool_name == "request_close_ticket":
        ticket_id = tool_args.get("ticket_id")
        reason = tool_args.get("reason")
        if not isinstance(ticket_id, int) or isinstance(ticket_id, bool):
            return {"ok": False, "error": "ticket_id 必须是整数"}
        if not isinstance(reason, str) or not reason.strip():
            return {"ok": False, "error": "reason 不能为空"}
        return tool_request_close_ticket(ticket_id, reason.strip())

    return {"ok": False, "error": f"未授权或未知的工具: {tool_name}"}


def handle_agent_chat(message: str) -> dict:
    """串联 Agent 规划与白名单工具执行。"""
    plan = plan_agent_action(message)
    if plan["tool_name"] is None:
        return {"mode": "chat", "reply": plan["reply"], "tool_result": None}

    tool_result = execute_tool_safely(plan["tool_name"], plan["tool_args"])
    return {
        "mode": "tool_call",
        "tool_name": plan["tool_name"],
        "tool_result": tool_result,
    }


def approve_action(action_id: str) -> dict:
    """审批通过待处理动作：在同一 SQLite 事务中更新工单与审批记录状态。"""
    conn = get_connection()
    try:
        action_row = conn.execute(
            "SELECT * FROM pending_actions WHERE action_id = ?",
            (action_id,),
        ).fetchone()
        if action_row is None:
            raise HTTPException(status_code=404, detail="待审批动作不存在")
        if action_row["status"] != "pending":
            raise HTTPException(status_code=400, detail="该动作已处理，不能重复审批")

        ticket_id = action_row["ticket_id"]
        ticket_row = conn.execute(
            "SELECT * FROM tickets WHERE id = ?",
            (ticket_id,),
        ).fetchone()
        if ticket_row is None:
            raise HTTPException(status_code=404, detail="关联工单不存在")

        conn.execute("UPDATE tickets SET status = 'closed' WHERE id = ?", (ticket_id,))
        conn.execute(
            "UPDATE pending_actions SET status = 'approved' WHERE action_id = ?",
            (action_id,),
        )
        conn.commit()

        updated_action = conn.execute(
            "SELECT * FROM pending_actions WHERE action_id = ?",
            (action_id,),
        ).fetchone()
        updated_ticket = conn.execute(
            "SELECT * FROM tickets WHERE id = ?",
            (ticket_id,),
        ).fetchone()
        return {
            "approved": True,
            "action": dict(updated_action),
            "ticket": dict(updated_ticket),
        }
    finally:
        conn.close()
