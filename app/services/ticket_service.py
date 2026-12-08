"""工单业务服务：整合参数化 SQL 持久化、LLM 脏输出清洗与 Fallback 降级。"""

import json
import logging

from fastapi import HTTPException

from app.db import get_connection
from app.llm_client import call_llm_extract
from app.schemas import ExtractedTicket, TicketCreate

logger = logging.getLogger(__name__)


def parse_llm_ticket(llm_raw_output: str) -> ExtractedTicket:
    """从大模型原始回复中剥离 Markdown 围栏与多余废话，提取并校验结构化工单。"""
    start = llm_raw_output.find("{")
    end = llm_raw_output.rfind("}")
    if start == -1 or end == -1 or start >= end:
        raise ValueError("未在模型输出中找到合法 JSON 对象")

    json_str = llm_raw_output[start : end + 1]
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise ValueError("模型输出 JSON 解析失败") from exc

    return ExtractedTicket.model_validate(data)


def _insert_ticket(
    *,
    title: str,
    customer: str,
    priority: int,
    category: str,
    parse_mode: str,
    raw_text: str,
) -> dict:
    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            INSERT INTO tickets (title, customer, priority, category, parse_mode, raw_text)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (title, customer, priority, category, parse_mode, raw_text),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def create_ticket(payload: TicketCreate) -> dict:
    """直接创建结构化工单。"""
    return _insert_ticket(
        title=payload.title,
        customer=payload.customer,
        priority=payload.priority,
        category=payload.category,
        parse_mode="manual",
        raw_text="",
    )


def create_ticket_from_text(raw_text: str) -> dict:
    """调用大模型从杂乱文本提取工单；失败时记录告警日志并降级兜底入库。"""
    try:
        llm_output = call_llm_extract(raw_text)
        extracted = parse_llm_ticket(llm_output)
        parse_mode = "llm"
    except Exception as exc:
        logger.warning("LLM 工单提取失败，触发 fallback 兜底: %s", exc)
        extracted = ExtractedTicket(title=raw_text[:30])
        parse_mode = "fallback"

    return _insert_ticket(
        title=extracted.title,
        customer=extracted.customer,
        priority=extracted.priority,
        category=extracted.category,
        parse_mode=parse_mode,
        raw_text=raw_text,
    )


def list_tickets(status: str | None = None) -> list[dict]:
    """查询工单列表，支持按状态筛选。"""
    conn = get_connection()
    try:
        if status is None:
            rows = conn.execute("SELECT * FROM tickets ORDER BY id ASC").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM tickets WHERE status = ? ORDER BY id ASC",
                (status,),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_ticket_stats() -> dict[str, int]:
    """使用 SQL GROUP BY 统计各客户名下的工单数。"""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT customer, COUNT(*) AS cnt FROM tickets GROUP BY customer"
        ).fetchall()
        return {row["customer"]: row["cnt"] for row in rows}
    finally:
        conn.close()


def close_ticket(ticket_id: int) -> dict:
    """直接关闭指定工单（若不存在则返回 404）。"""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "UPDATE tickets SET status = 'closed' WHERE id = ?",
            (ticket_id,),
        )
        conn.commit()
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Ticket not found")
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        return dict(row)
    finally:
        conn.close()
