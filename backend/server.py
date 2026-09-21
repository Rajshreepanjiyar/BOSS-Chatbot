import os
import uuid
from typing import Optional
from fastapi import FastAPI, File, UploadFile, Form, HTTPException, Header
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
import json

app = FastAPI(title="BOSS API")

# Project root is one level above this file (backend/)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------------- Lazy Loading Helpers ----------------
def get_backend():
    from .langgraph_backend import chatbot, retrieve_all_threads, delete_thread
    return chatbot, retrieve_all_threads, delete_thread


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
    """Return the authenticated user's threads (newest first).

    Each item includes a ``pdf_name`` field set to the most recent PDF
    filename for that thread (or None) for backward-compatible sidebar display.

    Unauthenticated requests receive an empty list.
    """
    token = _extract_token(authorization)
    user = _get_user_from_token(token)

    if not user:
        return {"threads": []}

    from .supabase_threads import get_user_threads
    from .supabase_pdf_metadata import get_thread_pdfs

    threads = get_user_threads(user["id"])

    # Annotate each thread with its most recent PDF name for the sidebar badge.
    for t in threads:
        try:
            pdfs = get_thread_pdfs(t["thread_id"])
            t["pdf_name"] = pdfs[-1]["file_name"] if pdfs else None
            t["pdf_count"] = len(pdfs)
        except Exception:
            t["pdf_name"] = None
            t["pdf_count"] = 0

    return {"threads": threads}


# =============================================================================
# THREADS — PDFs for a specific thread
# =============================================================================

@app.get("/api/threads/{thread_id}/pdfs")
def get_thread_pdf_list(thread_id: str, authorization: Optional[str] = Header(None)):
    """Return all PDF metadata rows for a thread.

    Ownership is verified before returning data.
    """
    user = _require_auth(authorization)

    from .supabase_threads import verify_thread_ownership
    if not verify_thread_ownership(thread_id, user["id"]):
        raise HTTPException(status_code=403, detail="You do not have permission to access this conversation.")

    from .supabase_pdf_metadata import get_thread_pdfs
    pdfs = get_thread_pdfs(thread_id)

    return {
        "thread_id": thread_id,
        "pdfs": [
            {
                "id": p["id"],
                "file_name": p["file_name"],
                "storage_path": p["storage_path"],
                "created_at": p["created_at"],
            }
            for p in pdfs
        ],
    }


# =============================================================================
# THREADS — Messages for a specific thread
# =============================================================================

@app.get("/api/threads/{thread_id}/messages")
def get_thread_messages(thread_id: str, authorization: Optional[str] = Header(None)):
    """Retrieve all messages for a specific conversation thread.

    Authenticated: ownership is verified before data is returned.
    Unauthenticated: no ownership check, metadata returned as empty.

    Response includes:
      - ``pdf_name``  — most recent PDF filename (backward compat for frontend)
      - ``pdfs``      — full list of all PDFs attached to this thread
    """
    token = _extract_token(authorization)
    user = _get_user_from_token(token)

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
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    continue
                if msg.content and isinstance(msg.content, str):
                    formatted_messages.append({"role": "assistant", "content": msg.content})

        title = "New Chat"
        pdfs = []
        pdf_name = None

        if user:
            # Thread title from Supabase
            from .supabase_client import get_supabase_service
            try:
                resp = (
                    get_supabase_service()
                    .table("threads")
                    .select("title")
                    .eq("id", thread_id)
                    .single()
                    .execute()
                )
                title = (resp.data or {}).get("title") or "New Chat"
            except Exception:
                pass

            # PDF list from pdf_documents
            from .supabase_pdf_metadata import get_thread_pdfs
            try:
                raw_pdfs = get_thread_pdfs(thread_id)
                pdfs = [
                    {
                        "id": p["id"],
                        "file_name": p["file_name"],
                        "created_at": p["created_at"],
                    }
                    for p in raw_pdfs
                ]
                # Most-recent PDF name for backward-compatible frontend display
                pdf_name = raw_pdfs[-1]["file_name"] if raw_pdfs else None
            except Exception:
                pass

        return {
            "thread_id": thread_id,
            "title": title,
            "pdf_name": pdf_name,   # backward compat: most recent PDF or None
            "pdfs": pdfs,           # full list for multi-PDF support
            "messages": formatted_messages,
        }
    except HTTPException:
        raise
    except Exception:
        return {
            "thread_id": thread_id,
            "title": "New Chat",
            "pdf_name": None,
            "pdfs": [],
            "messages": [],
        }


# =============================================================================
# CHAT — Streaming (SSE)
# =============================================================================

@app.post("/api/chat/stream")
def chat_stream_endpoint(req: ChatRequest, authorization: Optional[str] = Header(None)):
    """Stream response tokens in real-time using Server-Sent Events (SSE).

    Authenticated: thread upserted into Supabase PostgreSQL with verified user_id.
    Unauthenticated: LangGraph processes the message in-memory; no metadata saved.
    """
    from .chat_metadata import generate_chat_title
    from .supabase_threads import upsert_thread, update_thread_title

    token = _extract_token(authorization)
    user = _get_user_from_token(token)

    chatbot, _, _ = get_backend()
    from langchain_core.messages import HumanMessage, AIMessageChunk

    thread_id = req.thread_id or str(uuid.uuid4())

    if user:
        try:
            upsert_thread(thread_id, user["id"])
        except Exception:
            pass

    config = {"configurable": {"thread_id": thread_id}}
    inputs = {"messages": [HumanMessage(content=req.message)], "thread_id": thread_id}

    def event_generator():
        for message_chunk, metadata in chatbot.stream(
            inputs, config=config, stream_mode="messages"
        ):
            if hasattr(message_chunk, "tool_calls") and message_chunk.tool_calls:
                continue
            if hasattr(message_chunk, "tool_call_chunks") and message_chunk.tool_call_chunks:
                continue
            if isinstance(message_chunk, AIMessageChunk) and message_chunk.content:
                if isinstance(message_chunk.content, str):
                    payload = json.dumps({"chunk": message_chunk.content, "thread_id": thread_id})
                    yield f"data: {payload}\n\n"

        # Title generation (authenticated users only)
        title = None
        pdf_name = None
        if user:
            try:
                from .supabase_client import get_supabase_service
                resp = (
                    get_supabase_service()
                    .table("threads")
                    .select("title")
                    .eq("id", thread_id)
                    .single()
                    .execute()
                )
                title = (resp.data or {}).get("title")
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

            # Most recent PDF name for backward-compatible frontend chip
            try:
                from .supabase_pdf_metadata import get_thread_pdfs
                pdfs = get_thread_pdfs(thread_id)
                pdf_name = pdfs[-1]["file_name"] if pdfs else None
            except Exception:
                pass

        end_payload = json.dumps({
            "done": True,
            "thread_id": thread_id,
            "title": title or "New Chat",
            "pdf_name": pdf_name,
        })
        yield f"data: {end_payload}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


# =============================================================================
# CHAT — Non-streaming fallback
# =============================================================================

@app.post("/api/chat")
def chat_endpoint(req: ChatRequest, authorization: Optional[str] = Header(None)):
    """Non-streaming chat fallback."""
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
                .select("title")
                .eq("id", thread_id)
                .single()
                .execute()
            )
            title = (resp.data or {}).get("title")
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

        try:
            from .supabase_pdf_metadata import get_thread_pdfs
            pdfs = get_thread_pdfs(thread_id)
            pdf_name = pdfs[-1]["file_name"] if pdfs else None
        except Exception:
            pass

    return {
        "thread_id": thread_id,
        "response": response_text,
        "title": title,
        "pdf_name": pdf_name,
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
    """Upload a PDF, store it in Supabase Storage, save metadata, and index it for RAG.

    Flow:
      1. Verify JWT (required for persistent storage).
      2. Verify thread ownership (creates thread row if new).
      3. Upload PDF bytes to Supabase Storage: chat-pdfs/{user_id}/{thread_id}/{filename}
      4. Save row to pdf_documents table.
      5. Process PDF locally through RAG/FAISS (merged with existing index).

    Unauthenticated: PDF is processed locally for the session only —
    no Storage upload, no persistent metadata.
    """
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    token = _extract_token(authorization)
    user = _get_user_from_token(token)

    if not thread_id or thread_id == "null":
        thread_id = str(uuid.uuid4())

    content_bytes = await file.read()
    filename = file.filename

    # --- Authenticated path: Storage + metadata + RAG ---
    if user:
        # Ensure thread exists in Supabase (upsert is idempotent)
        from .supabase_threads import upsert_thread, verify_thread_ownership
        try:
            upsert_thread(thread_id, user["id"])
        except Exception:
            pass

        # Upload to Supabase Storage
        storage_path = None
        try:
            from .supabase_storage import upload_pdf as storage_upload
            storage_path = storage_upload(user["id"], thread_id, filename, content_bytes)
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to upload PDF to storage: {str(e)}"
            )

        # Save metadata to pdf_documents table
        try:
            from .supabase_pdf_metadata import save_pdf_metadata
            pdf_row = save_pdf_metadata(thread_id, user["id"], filename, storage_path)
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to save PDF metadata: {str(e)}"
            )

    # --- Process through RAG/FAISS (both auth and guest) ---
    try:
        from .tools.rag import process_pdf as rag_process
        result = rag_process(content_bytes, thread_id, filename)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to process PDF: {str(e)}")

    response = {
        "status": "success",
        "filename": filename,
        "thread_id": thread_id,
        "chunks": result.get("chunks", 0),
    }
    if user:
        response["pdf_id"] = pdf_row.get("id")

    return response


# =============================================================================
# THREADS — Delete
# =============================================================================

@app.delete("/api/threads/{thread_id}")
def remove_thread(thread_id: str, authorization: Optional[str] = Header(None)):
    """Delete a conversation thread completely.

    Authenticated:
      1. Verify ownership.
      2. Delete all PDF files from Supabase Storage.
      3. Delete PDF metadata rows from pdf_documents.
      4. Delete thread row from threads.
      5. Delete LangGraph checkpoints from PostgreSQL + local disk cache.

    Unauthenticated: only LangGraph checkpoint + local disk cleanup.
    """
    token = _extract_token(authorization)
    user = _get_user_from_token(token)

    if user:
        from .supabase_threads import verify_thread_ownership, delete_thread_supabase
        if not verify_thread_ownership(thread_id, user["id"]):
            raise HTTPException(
                status_code=403,
                detail="You do not have permission to delete this conversation."
            )

        # 1. Delete PDF files from Supabase Storage
        try:
            from .supabase_pdf_metadata import get_thread_pdfs
            from .supabase_storage import delete_pdf
            pdfs = get_thread_pdfs(thread_id)
            for pdf_row in pdfs:
                sp = pdf_row.get("storage_path")
                if sp:
                    try:
                        delete_pdf(sp)
                    except Exception:
                        pass
        except Exception:
            pass

        # 2. Delete PDF metadata rows
        try:
            from .supabase_pdf_metadata import delete_thread_pdf_metadata
            delete_thread_pdf_metadata(thread_id)
        except Exception:
            pass

        # 3. Delete thread metadata row from Supabase
        try:
            delete_thread_supabase(thread_id, user["id"])
        except Exception:
            pass

    # 4. Delete LangGraph checkpoints (PostgreSQL) + local uploaded_docs folder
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
