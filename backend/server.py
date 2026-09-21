import os
import uuid
import io
from typing import Optional
from fastapi import FastAPI, File, UploadFile, Form, HTTPException, Header
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import json

app = FastAPI(title="BOSS API")

# Project root is one level above this file (backend/)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------------- Lazy Loading Helpers ----------------
def get_backend():
    from .langgraph_backend import chatbot, retrieve_all_threads, delete_thread
    return chatbot, retrieve_all_threads, delete_thread

def get_rag():
    from .tools.rag import process_pdf
    return process_pdf

# ---------------- File Upload Helper Class ----------------
class FileWrapper:
    def __init__(self, content_bytes: bytes):
        self._buffer = content_bytes

    def getbuffer(self):
        return memoryview(self._buffer)

# ---------------- Pydantic Models ----------------
class ChatRequest(BaseModel):
    message: str
    thread_id: Optional[str] = None

class SignupRequest(BaseModel):
    email: str
    password: str

class LoginRequest(BaseModel):
    email: str
    password: str

# ---------------- Auth Helpers ----------------

def _extract_token(authorization: Optional[str]) -> Optional[str]:
    """Parse 'Bearer <token>' from the Authorization header."""
    if authorization and authorization.startswith("Bearer "):
        return authorization.split(" ", 1)[1].strip()
    return None


def _get_user_from_token(token: Optional[str]) -> Optional[dict]:
    """Validate a JWT and return {id, email}, or None for guests / invalid tokens."""
    if not token:
        return None
    from . import auth as _auth
    try:
        return _auth.get_current_user(token)
    except Exception:
        return None


def _require_auth(authorization: Optional[str]) -> dict:
    """Validate the Authorization header and return the user dict.

    Raises HTTP 401 if the token is missing or invalid.
    This is used on endpoints that must never serve unauthenticated requests.
    """
    token = _extract_token(authorization)
    user = _get_user_from_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user


# ---------------- Routes ----------------

@app.get("/")
def read_root():
    return FileResponse(os.path.join(BASE_DIR, "frontend", "index.html"))

@app.get("/style.css")
def read_css():
    return FileResponse(os.path.join(BASE_DIR, "frontend", "style.css"), media_type="text/css")

@app.get("/script.js")
def read_js():
    return FileResponse(os.path.join(BASE_DIR, "frontend", "script.js"), media_type="application/javascript")

@app.get("/auth.css")
def read_auth_css():
    return FileResponse(os.path.join(BASE_DIR, "frontend", "auth.css"), media_type="text/css")

@app.get("/auth.js")
def read_auth_js():
    return FileResponse(os.path.join(BASE_DIR, "frontend", "auth.js"), media_type="application/javascript")


# =============================================================================
# THREADS — List
# =============================================================================

@app.get("/api/threads")
def get_threads(authorization: Optional[str] = Header(None)):
    """Retrieve chat conversations for the current user.

    Authenticated users: threads fetched from Supabase PostgreSQL, scoped to
    their user_id (enforced by ownership check in supabase_threads.py).

    Unauthenticated requests receive an empty list — all persistent data
    requires authentication.
    """
    token = _extract_token(authorization)
    user = _get_user_from_token(token)

    if user:
        from .supabase_threads import get_user_threads
        threads = get_user_threads(user["id"])
        return {"threads": threads}

    # Guest / unauthenticated: no persistent storage, return empty list.
    return {"threads": []}


# =============================================================================
# THREADS — Messages for a specific thread
# =============================================================================

@app.get("/api/threads/{thread_id}/messages")
def get_thread_messages(thread_id: str, authorization: Optional[str] = Header(None)):
    """Retrieve all messages for a specific conversation thread.

    Authenticated users: ownership is verified against Supabase PostgreSQL
    before data is returned.  A user can never read another user's thread,
    even if they know the thread_id.

    Unauthenticated requests: no ownership check, metadata returned as empty.
    """
    token = _extract_token(authorization)
    user = _get_user_from_token(token)

    # --- Ownership check for authenticated users ---
    if user:
        from .supabase_threads import verify_thread_ownership
        if not verify_thread_ownership(thread_id, user["id"]):
            raise HTTPException(
                status_code=403,
                detail="You do not have permission to access this conversation."
            )

    chatbot, _, _ = get_backend()
    from langchain_core.messages import HumanMessage, AIMessage

    config = {"configurable": {"thread_id": thread_id}}
    try:
        state = chatbot.get_state(config)
        messages_raw = state.values.get("messages", [])

        formatted_messages = []
        for msg in messages_raw:
            if isinstance(msg, HumanMessage) or (hasattr(msg, "type") and msg.type == "human"):
                formatted_messages.append({"role": "user", "content": msg.content})
            elif isinstance(msg, AIMessage) or (hasattr(msg, "type") and msg.type == "ai"):
                # Filter out intermediate tool call requests
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    continue
                if msg.content and isinstance(msg.content, str):
                    formatted_messages.append({"role": "assistant", "content": msg.content})

        # Fetch title and pdf_name from Supabase PostgreSQL for authenticated users
        title = "New Chat"
        pdf_name = None
        if user:
            from .supabase_client import get_supabase_service
            resp = (
                get_supabase_service()
                .table("threads")
                .select("title, pdf_name")
                .eq("id", thread_id)
                .single()
                .execute()
            )
            sb_data = resp.data or {}
            title = sb_data.get("title") or "New Chat"
            pdf_name = sb_data.get("pdf_name")

        return {
            "thread_id": thread_id,
            "title": title,
            "pdf_name": pdf_name,
            "messages": formatted_messages
        }
    except HTTPException:
        raise
    except Exception:
        return {
            "thread_id": thread_id,
            "title": "New Chat",
            "pdf_name": None,
            "messages": []
        }


# =============================================================================
# CHAT — Streaming (SSE)
# =============================================================================

@app.post("/api/chat/stream")
def chat_stream_endpoint(req: ChatRequest, authorization: Optional[str] = Header(None)):
    """Stream response tokens in real-time using Server-Sent Events (SSE).

    Authenticated: thread is upserted into Supabase PostgreSQL with the
    verified user_id.  Title is generated via Groq and persisted to Supabase.

    Unauthenticated: LangGraph processes the message in-memory but no thread
    metadata is persisted (no SQLite fallback).
    """
    from .chat_metadata import generate_chat_title
    from .supabase_threads import upsert_thread, update_thread_title

    token = _extract_token(authorization)
    user = _get_user_from_token(token)

    chatbot, _, _ = get_backend()
    from langchain_core.messages import HumanMessage, AIMessageChunk

    thread_id = req.thread_id or str(uuid.uuid4())

    # Upsert thread into Supabase for authenticated users.
    # user_id is always taken from the verified JWT — never from the request.
    if user:
        try:
            upsert_thread(thread_id, user["id"])
        except Exception:
            pass  # Non-fatal — LangGraph checkpoint will still be stored.

    config = {"configurable": {"thread_id": thread_id}}
    inputs = {"messages": [HumanMessage(content=req.message)], "thread_id": thread_id}

    def event_generator():
        accumulated_chunks = []
        for message_chunk, metadata in chatbot.stream(
            inputs,
            config=config,
            stream_mode="messages"
        ):
            # Skip chunks that are part of a tool call
            if hasattr(message_chunk, "tool_calls") and message_chunk.tool_calls:
                continue
            if hasattr(message_chunk, "tool_call_chunks") and message_chunk.tool_call_chunks:
                continue

            if isinstance(message_chunk, AIMessageChunk) and message_chunk.content:
                if isinstance(message_chunk.content, str):
                    accumulated_chunks.append(message_chunk.content)
                    payload = json.dumps({
                        "chunk": message_chunk.content,
                        "thread_id": thread_id
                    })
                    yield f"data: {payload}\n\n"

        # Generate title after response finishes (only for authenticated users).
        # Check whether a title already exists in Supabase to avoid overwriting.
        title = None
        pdf_name = None
        if user:
            try:
                from .supabase_client import get_supabase_service
                resp = (
                    get_supabase_service()
                    .table("threads")
                    .select("title, pdf_name")
                    .eq("id", thread_id)
                    .single()
                    .execute()
                )
                sb_data = resp.data or {}
                title = sb_data.get("title")
                pdf_name = sb_data.get("pdf_name")
            except Exception:
                pass

            if not title and req.message:
                try:
                    title = generate_chat_title(req.message)
                except Exception:
                    title = req.message[:30].strip()
                try:
                    update_thread_title(thread_id, user["id"], title)
                except Exception:
                    pass

        end_payload = json.dumps({
            "done": True,
            "thread_id": thread_id,
            "title": title or "New Chat",
            "pdf_name": pdf_name
        })
        yield f"data: {end_payload}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


# =============================================================================
# CHAT — Non-streaming fallback
# =============================================================================

@app.post("/api/chat")
def chat_endpoint(req: ChatRequest, authorization: Optional[str] = Header(None)):
    """Send a message to the chatbot (non-streaming fallback).

    Authenticated: thread is upserted into Supabase PostgreSQL.
    Unauthenticated: LangGraph processes the message but no metadata is stored.
    """
    from .chat_metadata import generate_chat_title
    from .supabase_threads import upsert_thread, update_thread_title

    token = _extract_token(authorization)
    user = _get_user_from_token(token)

    chatbot, _, _ = get_backend()
    from langchain_core.messages import HumanMessage, AIMessage

    thread_id = req.thread_id or str(uuid.uuid4())

    if user:
        try:
            upsert_thread(thread_id, user["id"])
        except Exception:
            pass

    config = {"configurable": {"thread_id": thread_id}}
    inputs = {"messages": [HumanMessage(content=req.message)], "thread_id": thread_id}

    response = chatbot.invoke(inputs, config=config)
    messages = response.get("messages", [])

    response_text = ""
    for msg in reversed(messages):
        if isinstance(msg, AIMessage) or (hasattr(msg, "type") and msg.type == "ai"):
            if hasattr(msg, "tool_calls") and msg.tool_calls:
                continue
            if msg.content and isinstance(msg.content, str):
                response_text = msg.content
                break

    if not response_text:
        response_text = "I have processed your request."

    title = None
    pdf_name = None
    if user:
        try:
            from .supabase_client import get_supabase_service
            resp = (
                get_supabase_service()
                .table("threads")
                .select("title, pdf_name")
                .eq("id", thread_id)
                .single()
                .execute()
            )
            sb_data = resp.data or {}
            title = sb_data.get("title")
            pdf_name = sb_data.get("pdf_name")
        except Exception:
            pass

        if not title and req.message:
            try:
                title = generate_chat_title(req.message)
            except Exception:
                title = req.message[:30].strip()
            try:
                update_thread_title(thread_id, user["id"], title)
            except Exception:
                pass

    return {
        "thread_id": thread_id,
        "response": response_text,
        "title": title,
        "pdf_name": pdf_name
    }


# =============================================================================
# PDF UPLOAD
# =============================================================================

@app.post("/api/upload_pdf")
async def upload_pdf(
    file: UploadFile = File(...),
    thread_id: Optional[str] = Form(None),
    authorization: Optional[str] = Header(None),
):
    """Upload and process a PDF document for RAG.

    Authenticated: thread is upserted into Supabase PostgreSQL with
    pdf_name recorded.
    Unauthenticated: PDF is processed and stored on disk for the session,
    but no persistent metadata is saved.
    """
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    token = _extract_token(authorization)
    user = _get_user_from_token(token)

    if not thread_id or thread_id == "null":
        thread_id = str(uuid.uuid4())

    process_pdf_fn = get_rag()

    content_bytes = await file.read()
    wrapper = FileWrapper(content_bytes)

    try:
        res = process_pdf_fn(wrapper, thread_id)

        if user:
            from .supabase_threads import upsert_thread
            try:
                upsert_thread(thread_id, user["id"], pdf_name=file.filename)
            except Exception:
                pass

        return {
            "status": "success",
            "filename": file.filename,
            "thread_id": thread_id,
            "chunks": res.get("chunks", 0)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to process PDF: {str(e)}")


# =============================================================================
# THREADS — Delete
# =============================================================================

@app.delete("/api/threads/{thread_id}")
def remove_thread(thread_id: str, authorization: Optional[str] = Header(None)):
    """Delete a conversation thread completely.

    Authenticated: ownership is verified against Supabase PostgreSQL before
    deletion.  A 403 is returned if the requester does not own the thread.
    The thread row is deleted from Supabase and LangGraph checkpoints are
    removed from PostgreSQL.

    Unauthenticated: only LangGraph checkpoint cleanup is performed (no
    Supabase row to delete).
    """
    token = _extract_token(authorization)
    user = _get_user_from_token(token)

    if user:
        # Verify ownership before allowing deletion
        from .supabase_threads import verify_thread_ownership, delete_thread_supabase
        if not verify_thread_ownership(thread_id, user["id"]):
            raise HTTPException(
                status_code=403,
                detail="You do not have permission to delete this conversation."
            )
        # Delete thread metadata from Supabase PostgreSQL
        try:
            delete_thread_supabase(thread_id, user["id"])
        except Exception:
            pass

    # Clean up LangGraph checkpoints (PostgreSQL) and uploaded docs on disk
    _, _, delete_thread_fn = get_backend()
    try:
        delete_thread_fn(thread_id)
        return {"status": "success", "thread_id": thread_id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# AUTH ENDPOINTS (unchanged)
# =============================================================================

@app.post("/auth/signup")
def auth_signup(req: SignupRequest):
    """Create a new account via Supabase Auth."""
    from . import auth as _auth
    return _auth.signup(req.email, req.password)

@app.post("/auth/login")
def auth_login(req: LoginRequest):
    """Authenticate with email + password, return session tokens."""
    from . import auth as _auth
    return _auth.login(req.email, req.password)

@app.post("/auth/logout")
def auth_logout(authorization: Optional[str] = Header(None)):
    """Invalidate the user's server-side Supabase session."""
    from . import auth as _auth
    return _auth.logout()

@app.get("/auth/me")
def auth_me(authorization: Optional[str] = Header(None)):
    """Verify the access token and return the authenticated user's info."""
    from . import auth as _auth
    token = _extract_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required.")
    user = _auth.get_current_user(token)
    return {"user": user}

# =============================================================================

if __name__ == "__main__":
    import uvicorn
    print("Starting BOSS server...")
    uvicorn.run(app, host="127.0.0.1", port=5000)
