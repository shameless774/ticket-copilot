"""统一 LLM 调用适配器：支持 OpenAI 兼容真模型与确定性离线模拟双模式。"""

import json
import re

from app.config import get_api_key, get_base_url, get_model_name

EXTRACT_SYSTEM_PROMPT = """你是一个企业技术支持工单分拣助手。
请从用户消息中提取工单信息，并严格只返回如下 JSON 格式（不要输出任何额外解释）：
{
  "title": "不超过20字的简短工单标题",
  "customer": "客户姓名，未提及则填 unknown",
  "priority": 1到5的整数（1最紧急，3普通，5建议）,
  "category": "只能从 bug / data_issue / feature / other 中选一个"
}"""

TOOLS_SCHEMA: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "lookup_ticket",
            "description": "根据工单ID查询工单状态、标题和客户信息",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "integer", "description": "工单编号"},
                },
                "required": ["ticket_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_close_ticket",
            "description": "提交关闭工单申请（高风险写操作，必须生成待审批动作，不会直接修改状态）",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "integer", "description": "要申请关闭的工单编号"},
                    "reason": {"type": "string", "description": "关闭原因"},
                },
                "required": ["ticket_id", "reason"],
            },
        },
    },
]


def _get_openai_client():
    from openai import OpenAI

    return OpenAI(
        api_key=get_api_key(),
        base_url=get_base_url(),
        timeout=15.0,
    )


def call_llm_extract(raw_text: str) -> str:
    """提取非结构化工单文本；未配置 API Key 时走离线 Mock。"""
    if not get_api_key():
        if "乱码" in raw_text:
            return (
                "已提取：\n```json\n"
                '{"title": "财务报表导出乱码", "customer": "张伟", "priority": 1, "category": "data_issue"}\n'
                "```"
            )
        if "504" in raw_text:
            return '{"title": "登录页面504超时", "priority": "2", "category": "bug"}'
        if "坏掉测试" in raw_text:
            return "模型异常 {broken json"
        return json.dumps(
            {"title": raw_text[:20], "customer": "unknown", "priority": 3, "category": "other"},
            ensure_ascii=False,
        )

    client = _get_openai_client()
    resp = client.chat.completions.create(
        model=get_model_name(),
        temperature=0,
        messages=[
            {"role": "system", "content": EXTRACT_SYSTEM_PROMPT},
            {"role": "user", "content": raw_text},
        ],
    )
    return resp.choices[0].message.content or ""


def call_rag_llm(question: str, contexts: list[dict]) -> str:
    """严格基于检索片段作答；未配置 API Key 时走离线 Mock。"""
    if not get_api_key():
        return f"根据 {contexts[0]['source']} 的说明：{contexts[0]['text']}"

    context_block = "\n".join(
        f"[参考{i + 1} | 来源: {c['source']}] {c['text']}" for i, c in enumerate(contexts)
    )
    client = _get_openai_client()
    resp = client.chat.completions.create(
        model=get_model_name(),
        temperature=0,
        messages=[
            {
                "role": "system",
                "content": (
                    "你是企业知识助手。请严格只根据【参考资料】回答并在句末标注来源文件名；"
                    "若参考资料不足以回答，请明确告知未找到相关信息，严禁编造。"
                ),
            },
            {"role": "user", "content": f"【参考资料】\n{context_block}\n\n【问题】\n{question}"},
        ],
    )
    return resp.choices[0].message.content or ""


def plan_agent_action(user_message: str) -> dict:
    """让大模型决定调用哪个工具；未配置 API Key 时走离线 Mock。"""
    if not get_api_key():
        if "删库" in user_message or "危险" in user_message:
            return {"tool_name": "drop_database", "tool_args": {"target": "all"}, "reply": None}
        match = re.search(r"\d+", user_message)
        if "关闭" in user_message and match:
            return {
                "tool_name": "request_close_ticket",
                "tool_args": {"ticket_id": int(match.group()), "reason": "用户请求关闭"},
                "reply": None,
            }
        if "查" in user_message and match:
            return {
                "tool_name": "lookup_ticket",
                "tool_args": {"ticket_id": int(match.group())},
                "reply": None,
            }
        return {"tool_name": None, "tool_args": {}, "reply": "请告诉我您要查询或关闭的工单编号。"}

    client = _get_openai_client()
    resp = client.chat.completions.create(
        model=get_model_name(),
        temperature=0,
        tools=TOOLS_SCHEMA,
        messages=[
            {
                "role": "system",
                "content": "你是工单助手。如果用户要查工单或申请关闭工单，请调用对应工具；否则直接回复。",
            },
            {"role": "user", "content": user_message},
        ],
    )
    msg = resp.choices[0].message
    if msg.tool_calls:
        tc = msg.tool_calls[0]
        try:
            args = json.loads(tc.function.arguments or "{}")
        except json.JSONDecodeError:
            args = {}
        return {"tool_name": tc.function.name, "tool_args": args, "reply": None}

    return {"tool_name": None, "tool_args": {}, "reply": msg.content or ""}
