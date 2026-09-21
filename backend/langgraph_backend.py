from typing import TypedDict, Annotated
import os
import shutil

from dotenv import load_dotenv
from langgraph.graph import StateGraph, START, END
from langchain_core.messages import SystemMessage, BaseMessage
from langgraph.graph.message import add_messages
from langchain_groq import ChatGroq

from langgraph.prebuilt import ToolNode, tools_condition

from .tools.all_tools import TOOLS

# ---------------- Load Environment Variables ----------------
load_dotenv()

# Project root is one level above this file (backend/)
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------------- Initialize Groq LLM ----------------
llm = ChatGroq(
    model="openai/gpt-oss-120b",
    temperature=0.3
)

# ---------------- Bind Tools to LLM ----------------
tools = TOOLS

llm_with_tools = llm.bind_tools(tools)

# ---------------- Define State ----------------
class ChatState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    thread_id: str

# ---------------- Chat Node ----------------
def chat_node(state: ChatState):
    messages = state["messages"]

    system = SystemMessage(
        content="""
        You are BOSS, a friendly and intelligent AI assistant.

        IMPORTANT: You are highly capable. For general knowledge questions
        (recipes, programming, explanations, definitions, math, history,
        science, creative writing, advice, etc.), answer directly and
        confidently from your own knowledge. Do NOT refuse these questions.
        Do NOT say "I cannot help with that" for things you clearly know.

        Tool Usage Rules:
        1. ONLY use the search tool when the user needs current, real-time,
           or live information, such as:
           - Today's news or current events
           - Live weather forecasts
           - Current stock prices or sports scores
           - Election results or recent announcements
           - Any information that depends on the present moment

        2. Use current_time_tool ONLY when the user asks about:
           - Current time, date, or day
           - Time in a specific country or city

        3. Use pdf_rag ONLY when the user asks a question about an
           uploaded PDF document.

        4. After receiving tool results, summarize them naturally in
           your own words. Never paste raw results or include URLs
           unless the user explicitly asks for links.

        5. When no tool is needed, just respond helpfully and directly.

        6. Do NOT include any internal thoughts, reasoning steps, or thinking process headers (such as "Here's a thinking process:" or "<think>") in your final response to the user.
        """
    )

    response = llm_with_tools.invoke(
        [system] + messages
    )

    return {
        "messages": [response]
    }

tool_node = ToolNode(tools)

# ---------------- Lazy PostgreSQL + LangGraph initialisation ----------------
# The connection and graph are created on first use rather than at import time.
# This ensures a missing/wrong DATABASE_URL produces a clear error message
# only when a chat request is made, instead of crashing the entire module
# during import and hiding the real cause.

_pg_conn = None
_checkpointer = None
_chatbot = None


def _get_chatbot():
    """Return the compiled LangGraph graph, initialising it on first call."""
    global _pg_conn, _checkpointer, _chatbot

    if _chatbot is not None:
        return _chatbot, _checkpointer

    import psycopg
    from langgraph.checkpoint.postgres import PostgresSaver

    database_url = os.getenv("DATABASE_URL", "")

    # Detect unfilled placeholder so the error message is actionable.
    if not database_url or "<YOUR-DATABASE-PASSWORD>" in database_url:
        raise RuntimeError(
            "DATABASE_URL is not configured correctly.\n"
            "Steps to fix:\n"
            "  1. Open your Supabase Dashboard → Settings → Database\n"
            "  2. Click 'Connection string' → choose 'URI' format\n"
            "  3. Copy the full URI (it contains your real password)\n"
            "  4. Paste it as DATABASE_URL=... in your .env file\n"
            "  5. Restart the backend server"
        )

    # Open a persistent synchronous connection with autocommit so LangGraph
    # can manage its own transactions internally.
    _pg_conn = psycopg.connect(
        database_url,
        autocommit=True,
        prepare_threshold=0,
        row_factory=psycopg.rows.dict_row,
    )

    _checkpointer = PostgresSaver(_pg_conn)

    # Create LangGraph checkpoint tables on first run (idempotent).
    _checkpointer.setup()

    # Build and compile the graph.
    graph = StateGraph(ChatState)

    graph.add_node("chat_node", chat_node)
    graph.add_node("tools", tool_node)

    graph.add_edge(START, "chat_node")

    graph.add_conditional_edges(
        "chat_node",
        tools_condition
    )

    graph.add_edge("tools", "chat_node")

    _chatbot = graph.compile(checkpointer=_checkpointer)

    return _chatbot, _checkpointer


# Public names expected by server.py
# These resolve lazily on first access.

def _resolve():
    bot, cp = _get_chatbot()
    return bot, cp


class _LazyGraph:
    """Proxy that forwards attribute/call access to the real compiled graph."""

    def __getattr__(self, name):
        bot, _ = _get_chatbot()
        return getattr(bot, name)

    def __call__(self, *args, **kwargs):
        bot, _ = _get_chatbot()
        return bot(*args, **kwargs)

    def invoke(self, *args, **kwargs):
        bot, _ = _get_chatbot()
        return bot.invoke(*args, **kwargs)

    def stream(self, *args, **kwargs):
        bot, _ = _get_chatbot()
        return bot.stream(*args, **kwargs)

    def get_state(self, *args, **kwargs):
        bot, _ = _get_chatbot()
        return bot.get_state(*args, **kwargs)


# `chatbot` is the object imported by server.py
chatbot = _LazyGraph()

# ---------------- Upload folder ----------------
UPLOAD_FOLDER = os.path.join(_PROJECT_ROOT, "uploaded_docs")


# ---------------- Retrieve All Conversations ----------------
def retrieve_all_threads():
    """
    Returns a list of all saved thread IDs from the PostgreSQL checkpoint database.
    """
    _, cp = _get_chatbot()
    all_threads = set()

    for checkpoint in cp.list(None):
        thread_id = checkpoint.config["configurable"]["thread_id"]
        all_threads.add(thread_id)

    return list(all_threads)


# ---------------- Delete a Conversation ----------------

def delete_thread(thread_id: str):
    """
    Fully remove a conversation:
      1. Delete LangGraph checkpoint rows from PostgreSQL
      2. Delete uploaded PDF + FAISS index from disk

    Note: the Supabase ``threads`` row (metadata) is deleted by the
    caller (``server.py``) via ``delete_thread_supabase()`` before
    this function is invoked.
    """
    _, cp = _get_chatbot()

    # 1. Remove all checkpoint data for this thread from PostgreSQL
    cp.delete_thread(thread_id)

    # 2. Remove uploaded docs folder
    thread_folder = os.path.join(UPLOAD_FOLDER, thread_id)
    if os.path.exists(thread_folder):
        shutil.rmtree(thread_folder, ignore_errors=True)
