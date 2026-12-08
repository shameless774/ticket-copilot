"""企业知识库 RAG 服务：从硬盘加载 Markdown 文档 + RBAC 前置权限过滤 + 防幻觉拒答。"""

import json
import logging
import re
from pathlib import Path

from app.config import KB_DIR
from app.llm_client import call_rag_llm

logger = logging.getLogger(__name__)

_KNOWLEDGE_CHUNKS: list[dict] = []


def chunk_text(text: str, chunk_size: int = 75, overlap: int = 20) -> list[str]:
    """按固定长度与重叠窗口切分长文本。"""
    cleaned = " ".join(text.split())
    if len(cleaned) <= chunk_size:
        return [cleaned] if cleaned else []

    chunks: list[str] = []
    step = chunk_size - overlap
    start = 0
    while start < len(cleaned):
        end = start + chunk_size
        chunks.append(cleaned[start:end])
        if end >= len(cleaned):
            break
        start += step
    return chunks


def load_knowledge_chunks(kb_dir: Path | None = None) -> list[dict]:
    """从 kb_docs/manifest.json 与真实 .md 文档加载知识库切片与权限元数据。"""
    target_dir = kb_dir or KB_DIR
    manifest_path = target_dir / "manifest.json"
    if not manifest_path.exists():
        logger.warning("知识库清单不存在: %s", manifest_path)
        return []

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    chunks: list[dict] = []
    for entry in manifest:
        doc_path = target_dir / entry["filename"]
        if not doc_path.exists():
            logger.warning("跳过缺失文档: %s", doc_path)
            continue
        content = doc_path.read_text(encoding="utf-8")
        for idx, piece in enumerate(chunk_text(content, chunk_size=75, overlap=20)):
            chunks.append(
                {
                    "chunk_id": f"{entry['doc_id']}#chunk_{idx}",
                    "source": entry["filename"],
                    "allowed_roles": entry["allowed_roles"],
                    "text": piece,
                }
            )
    return chunks


def refresh_knowledge_index(kb_dir: Path | None = None) -> int:
    """刷新内存知识库索引并返回加载的切片数量。"""
    global _KNOWLEDGE_CHUNKS
    _KNOWLEDGE_CHUNKS = load_knowledge_chunks(kb_dir)
    return len(_KNOWLEDGE_CHUNKS)


def tokenize(text: str) -> set[str]:
    """提取英文数字词与中文双字 2-gram。"""
    lowered = text.lower()
    ascii_tokens = set(re.findall(r"[a-z0-9_.-]+", lowered))
    cn_chars = re.findall(r"[\u4e00-\u9fff]", lowered)
    cn_bigrams = {cn_chars[i] + cn_chars[i + 1] for i in range(len(cn_chars) - 1)}
    return ascii_tokens | cn_bigrams


def retrieve_chunks(query: str, user_role: str, top_k: int = 2) -> list[dict]:
    """RBAC 权限前置过滤 + 相关性检索 Top K。"""
    if top_k <= 0:
        return []
    if not _KNOWLEDGE_CHUNKS:
        refresh_knowledge_index()

    query_tokens = tokenize(query)
    if not query_tokens:
        return []

    candidates: list[dict] = []
    for chunk in _KNOWLEDGE_CHUNKS:
        allowed = chunk["allowed_roles"]
        if "all" not in allowed and user_role not in allowed:
            continue
        score = len(query_tokens & tokenize(chunk["text"]))
        if score == 0:
            continue
        candidates.append(
            {
                "chunk_id": chunk["chunk_id"],
                "source": chunk["source"],
                "text": chunk["text"],
                "score": score,
            }
        )
    return sorted(candidates, key=lambda item: item["score"], reverse=True)[:top_k]


def ask_knowledge_base(question: str, user_role: str) -> dict:
    """执行企业级 RAG 问答（未命中直接短路拒答；模型异常时降级返回命中原文）。"""
    hits = retrieve_chunks(question, user_role, top_k=2)
    if not hits:
        return {
            "answer": "知识库中暂无与您权限匹配的参考信息，无法回答该问题。",
            "sources": [],
            "grounded": False,
        }

    sources: list[str] = []
    for h in hits:
        if h["source"] not in sources:
            sources.append(h["source"])

    try:
        answer = call_rag_llm(question, hits)
    except Exception as exc:
        logger.warning("RAG 模型调用异常，降级返回参考片段: %s", exc)
        return {
            "answer": "大模型暂不可用，请直接查看以下参考片段。",
            "sources": sources,
            "grounded": False,
            "matched_chunks": hits,
        }

    return {
        "answer": answer,
        "sources": sources,
        "grounded": True,
        "matched_chunks": hits,
    }
