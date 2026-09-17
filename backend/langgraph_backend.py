from typing import TypedDict, Annotated
import sqlite3
import os

from dotenv import load_dotenv
from langgraph.graph import StateGraph, START, END
from langchain_core.messages import SystemMessage, BaseMessage
from langgraph.graph.message import add_messages
from langgraph.checkpoint.sqlite import SqliteSaver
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

# ---------------- SQLite Connection ----------------
# Use absolute path to chatbot.db at the project root so it resolves
# correctly regardless of the working directory when uvicorn is started.
conn = sqlite3.connect(
    os.path.join(_PROJECT_ROOT, "chatbot.db"),
    check_same_thread=False
)

# ---------------- Checkpointer ----------------
checkpointer = SqliteSaver(conn)

# ---------------- Create Graph ----------------
graph = StateGraph(ChatState)

graph.add_node("chat_node", chat_node)
graph.add_node("tools", tool_node)

graph.add_edge(START, "chat_node")

graph.add_conditional_edges(
    "chat_node",
    tools_condition
)

graph.add_edge(
    "tools",
    "chat_node"
)


# ---------------- Compile Graph ----------------
chatbot = graph.compile(
    checkpointer=checkpointer
)

# ---------------- Retrieve All Conversations ----------------
def retrieve_all_threads():
    """
    Returns a list of all saved thread IDs from the SQLite checkpoint database.
    """
    all_threads = set()

    for checkpoint in checkpointer.list(None):
        thread_id = checkpoint.config["configurable"]["thread_id"]
        all_threads.add(thread_id)

    return list(all_threads)


# ---------------- Delete a Conversation ----------------
import shutil

UPLOAD_FOLDER = os.path.join(_PROJECT_ROOT, "uploaded_docs")


def delete_thread(thread_id: str):
    """
    Fully remove a conversation:
      1. Delete LangGraph checkpoint rows from SQLite
      2. Delete uploaded PDF + FAISS index from disk
      3. Delete chat metadata row
    """
    from .chat_metadata import delete_chat_metadata

    # 1. Remove checkpoint data from all LangGraph tables
    cursor = conn.cursor()
    for table in ["checkpoints", "checkpoint_writes",
                   "checkpoint_blobs", "checkpoint_migrations"]:
        try:
            cursor.execute(
                f"DELETE FROM {table} WHERE thread_id = ?",
                (thread_id,),
            )
        except Exception:
            pass
    conn.commit()

    # 2. Remove uploaded docs folder
    thread_folder = os.path.join(UPLOAD_FOLDER, thread_id)
    if os.path.exists(thread_folder):
        shutil.rmtree(thread_folder, ignore_errors=True)

    # 3. Remove metadata
    delete_chat_metadata(thread_id)
