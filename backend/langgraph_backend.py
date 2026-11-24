"""
langgraph_backend.py
--------------------
LangGraph chatbot engine with tool support and conversation checkpointing.
Handles conversation flow, tool calls, and message persistence (PostgreSQL / SQLite).
"""

from __future__ import annotations
import os
import sys
import shutil
from typing import TypedDict, Annotated, Optional
from dotenv import load_dotenv

from langgraph.graph import StateGraph, START
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_core.messages import SystemMessage, BaseMessage, HumanMessage, AIMessage, AIMessageChunk
from langchain_groq import ChatGroq

try:
    from .tools.all_tools import TOOLS
except (ImportError, ValueError):
    from tools.all_tools import TOOLS

load_dotenv()

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOAD_FOLDER = os.path.join(_PROJECT_ROOT, "uploaded_docs")

# ---------------------------------------------------------------------------
# State & Graph Setup
# ---------------------------------------------------------------------------

class ChatState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    thread_id: str


SYSTEM_PROMPT = SystemMessage(
    content="""
    You are BOSS, a friendly and intelligent AI assistant.

    For general knowledge questions (recipes, programming, explanations, math, history,
    science, creative writing, advice, etc.), answer directly and confidently from your
    own knowledge. Do NOT refuse these questions.

    Tool Usage Rules:
    1. ONLY use the search tool when the user needs current, real-time, or live information.
    2. Use current_time_tool ONLY when the user asks about current time, date, or day.
    3. Use pdf_rag ONLY when the user asks a question about an uploaded PDF document.
    4. After receiving tool results, summarize them naturally in your own words. Never paste raw results or URLs.
    5. When no tool is needed, respond helpfully and directly.
    6. Do NOT include any internal thoughts, reasoning steps, or thinking tags in your final response.
    """
)

llm = ChatGroq(model="openai/gpt-oss-120b", temperature=0.3)
llm_with_tools = llm.bind_tools(TOOLS)
tool_node = ToolNode(TOOLS)


def chat_node(state: ChatState):
    """Processes messages with the LLM and tool definitions."""
    messages = state["messages"]
    response = llm_with_tools.invoke([SYSTEM_PROMPT] + messages)
    return {"messages": [response]}


# ---------------------------------------------------------------------------
# Checkpointer & Compiled Graph
# ---------------------------------------------------------------------------

_chatbot = None
_checkpointer = None


def _get_chatbot():
    """Lazily initialize checkpointer (PostgreSQL if available, else SQLite) and compile graph."""
    global _chatbot, _checkpointer
    if _chatbot is not None:
        return _chatbot, _checkpointer

    database_url = os.getenv("DATABASE_URL", "")
    if database_url and "<YOUR-DATABASE-PASSWORD>" not in database_url:
        try:
            import psycopg
            from langgraph.checkpoint.postgres import PostgresSaver

            conn = psycopg.connect(
                database_url,
                autocommit=True,
                prepare_threshold=0,
                row_factory=psycopg.rows.dict_row,
                connect_timeout=4,
            )
            _checkpointer = PostgresSaver(conn)
            _checkpointer.setup()
        except Exception as e:
            print(f"PostgreSQL connection failed ({e}). Falling back to local SQLite.")
            _checkpointer = None

    if _checkpointer is None:
        import sqlite3
        from langgraph.checkpoint.sqlite import SqliteSaver

        db_path = os.path.join(_PROJECT_ROOT, "chatbot.db")
        sqlite_conn = sqlite3.connect(db_path, check_same_thread=False)
        _checkpointer = SqliteSaver(sqlite_conn)
        _checkpointer.setup()

    graph = StateGraph(ChatState)
    graph.add_node("chat_node", chat_node)
    graph.add_node("tools", tool_node)
    graph.add_edge(START, "chat_node")
    graph.add_conditional_edges("chat_node", tools_condition)
    graph.add_edge("tools", "chat_node")

    _chatbot = graph.compile(checkpointer=_checkpointer)
    return _chatbot, _checkpointer


class _LazyChatbotProxy:
    """Proxy forwarding calls to lazily compiled LangGraph instance."""
    def __getattr__(self, name):
        bot, _ = _get_chatbot()
        return getattr(bot, name)

    def stream(self, *args, **kwargs):
        bot, _ = _get_chatbot()
        return bot.stream(*args, **kwargs)

    def get_state(self, *args, **kwargs):
        bot, _ = _get_chatbot()
        return bot.get_state(*args, **kwargs)


chatbot = _LazyChatbotProxy()


# ---------------------------------------------------------------------------
# Thread Messages & Cleanup Helpers
# ---------------------------------------------------------------------------

def get_thread_messages_list(thread_id: str) -> list[dict]:
    """Retrieve and format chat history messages from LangGraph checkpoint for a thread."""
    bot, _ = _get_chatbot()
    config = {"configurable": {"thread_id": thread_id}}
    try:
        state = bot.get_state(config)
        messages_raw = state.values.get("messages", [])
        formatted = []
        for msg in messages_raw:
            if isinstance(msg, HumanMessage) or getattr(msg, "type", None) == "human":
                formatted.append({"role": "user", "content": msg.content})
            elif isinstance(msg, AIMessage) or getattr(msg, "type", None) == "ai":
                if getattr(msg, "tool_calls", None):
                    continue
                if msg.content and isinstance(msg.content, str):
                    formatted.append({"role": "assistant", "content": msg.content})
        return formatted
    except Exception:
        return []


def retrieve_all_threads() -> list[str]:
    """List all thread IDs saved in the LangGraph checkpointer."""
    _, cp = _get_chatbot()
    all_threads = set()
    try:
        for checkpoint in cp.list(None):
            t_id = checkpoint.config.get("configurable", {}).get("thread_id")
            if t_id:
                all_threads.add(t_id)
    except Exception:
        pass
    return list(all_threads)


def delete_thread(thread_id: str) -> None:
    """Delete checkpoint data for thread and remove local document cache."""
    _, cp = _get_chatbot()
    try:
        cp.delete_thread(thread_id)
    except Exception:
        pass

    thread_folder = os.path.join(UPLOAD_FOLDER, thread_id)
    if os.path.exists(thread_folder):
        shutil.rmtree(thread_folder, ignore_errors=True)
