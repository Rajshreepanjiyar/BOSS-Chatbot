"""
server.py
---------
FastAPI application entry point for the BOSS AI Chatbot.
Exposes clean REST routes for Auth, Chat, and PDF RAG workflows.
"""

from __future__ import annotations
import os
import sys
import uuid
import json
from typing import Optional

# Ensure project root and backend dir are in sys.path for direct script or uvicorn execution
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))

for p in [BASE_DIR, BACKEND_DIR]:
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI, File, UploadFile, Form, HTTPException, Depends, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from langchain_core.messages import HumanMessage, AIMessageChunk

try:
    from . import auth
    from .supabase_threads import (
        upsert_thread,
        update_thread_title,
        get_thread_title,
        get_user_threads,
        verify_ownership_or_403,
        delete_thread_supabase,
        generate_chat_title,
    )
    from .supabase_storage import upload_pdf as storage_upload_pdf, delete_thread_pdfs
    from .supabase_pdf_metadata import (
        save_pdf_metadata,
        get_thread_pdfs,
        get_latest_pdf_name,
        delete_thread_pdf_metadata,
    )
    from .langgraph_backend import (
        chatbot,
        get_thread_messages_list,
        delete_thread as delete_langgraph_thread,
    )
    from .tools.rag import process_pdf as rag_process_pdf
except (ImportError, ValueError):
    import auth
    from supabase_threads import (
        upsert_thread,
        update_thread_title,
        get_thread_title,
        get_user_threads,
        verify_ownership_or_403,
        delete_thread_supabase,
        generate_chat_title,
    )
    from supabase_storage import upload_pdf as storage_upload_pdf, delete_thread_pdfs
    from supabase_pdf_metadata import (
        save_pdf_metadata,
        get_thread_pdfs,
        get_latest_pdf_name,
        delete_thread_pdf_metadata,
    )
    from langgraph_backend import (
        chatbot,
        get_thread_messages_list,
        delete_thread as delete_langgraph_thread,
    )
    from tools.rag import process_pdf as rag_process_pdf

app = FastAPI(title="BOSS API")

FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")
bearer_security = HTTPBearer(auto_error=False)


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------

class AuthRequest(BaseModel):
    email: str
    password: str


class ChatRequest(BaseModel):
    message: str
    thread_id: Optional[str] = None


# ---------------------------------------------------------------------------
# Reusable Auth Dependencies
# ---------------------------------------------------------------------------

def get_current_user_optional(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer_security),
) -> Optional[dict]:
    """Return verified user dict {id, email} if token is valid, or None for guests."""
    if not creds or not creds.credentials:
        return None
    return auth.get_user_from_token(creds.credentials)


def get_current_user_required(
    user: Optional[dict] = Depends(get_current_user_optional),
) -> dict:
    """Ensure request has a valid authenticated session; raises 401 otherwise."""
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user


# ===========================================================================
# Authentication Endpoints
# ===========================================================================

@app.post("/auth/signup")
def signup_endpoint(req: AuthRequest):
    """Register new account via Supabase Auth."""
    return auth.signup(req.email, req.password)


@app.post("/auth/login")
def login_endpoint(req: AuthRequest):
    """Authenticate with email and password via Supabase Auth."""
    return auth.login(req.email, req.password)


@app.post("/auth/logout")
def logout_endpoint():
    """Sign out user from Supabase."""
    return auth.logout()


@app.get("/auth/me")
def me_endpoint(user: dict = Depends(get_current_user_required)):
    """Return user info for verified session."""
    return {"user": user}


# ===========================================================================
# Chat Management Endpoints
# ===========================================================================

@app.get("/api/threads")
def list_threads(user: Optional[dict] = Depends(get_current_user_optional)):
    """List authenticated user's conversations. Guests receive an empty list."""
    if not user:
        return {"threads": []}

    threads = get_user_threads(user["id"])
    for t in threads:
        t["pdf_name"] = get_latest_pdf_name(t["thread_id"])
    return {"threads": threads}


@app.get("/api/threads/{thread_id}/messages")
def get_thread_messages(
    thread_id: str,
    user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    Retrieve message history and attached PDF metadata for a thread.
    Verifies ownership for authenticated users.
    """
    title = "New Chat"
    pdfs = []
    pdf_name = None

    if user:
        verify_ownership_or_403(thread_id, user["id"])
        title = get_thread_title(thread_id) or "New Chat"
        pdfs = get_thread_pdfs(thread_id)
        pdf_name = pdfs[-1]["file_name"] if pdfs else None

    messages = get_thread_messages_list(thread_id)
    return {
        "thread_id": thread_id,
        "title": title,
        "pdf_name": pdf_name,
        "pdfs": [
            {
                "id": p.get("id"),
                "file_name": p.get("file_name"),
                "created_at": p.get("created_at"),
            }
            for p in pdfs
        ],
        "messages": messages,
    }


@app.post("/api/chat/stream")
def stream_chat(
    req: ChatRequest,
    user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    Stream chatbot response tokens in real-time via Server-Sent Events (SSE).
    Saves conversation checkpoint in LangGraph and metadata in Supabase.
    """
    thread_id = req.thread_id or str(uuid.uuid4())

    if user:
        try:
            upsert_thread(thread_id, user["id"])
        except Exception:
            pass

    config = {"configurable": {"thread_id": thread_id}}
    inputs = {"messages": [HumanMessage(content=req.message)], "thread_id": thread_id}

    def event_generator():
        # Stream response chunks from LangGraph
        for chunk, _ in chatbot.stream(inputs, config=config, stream_mode="messages"):
            if getattr(chunk, "tool_calls", None) or getattr(chunk, "tool_call_chunks", None):
                continue
            if isinstance(chunk, AIMessageChunk) and chunk.content and isinstance(chunk.content, str):
                yield f"data: {json.dumps({'chunk': chunk.content, 'thread_id': thread_id})}\n\n"

        # Post-generation metadata: auto-generate title on first message
        title = "New Chat"
        pdf_name = None

        if user:
            existing_title = get_thread_title(thread_id)
            if existing_title:
                title = existing_title
            elif req.message:
                title = generate_chat_title(req.message)
                try:
                    update_thread_title(thread_id, user["id"], title)
                except Exception:
                    pass

            pdf_name = get_latest_pdf_name(thread_id)

        yield f"data: {json.dumps({'done': True, 'thread_id': thread_id, 'title': title, 'pdf_name': pdf_name})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.delete("/api/threads/{thread_id}")
def delete_thread_endpoint(
    thread_id: str,
    user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    Delete a conversation thread completely:
    Supabase Storage PDFs, PDF metadata rows, Supabase thread row,
    and LangGraph checkpoints + local index files.
    """
    if user:
        verify_ownership_or_403(thread_id, user["id"])
        delete_thread_pdfs(user["id"], thread_id)
        delete_thread_pdf_metadata(thread_id)
        delete_thread_supabase(thread_id, user["id"])

    delete_langgraph_thread(thread_id)
    return {"status": "success", "thread_id": thread_id}


# ===========================================================================
# PDF Upload and RAG Endpoint
# ===========================================================================

@app.post("/api/upload_pdf")
async def upload_pdf_endpoint(
    file: UploadFile = File(...),
    thread_id: Optional[str] = Form(None),
    user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    Upload a PDF document.
    - Authenticated users: saves to Supabase Storage and records metadata.
    - All users: indexes into FAISS vector store for multi-PDF RAG retrieval.
    """
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    thread_id = thread_id if thread_id and thread_id != "null" else str(uuid.uuid4())
    content_bytes = await file.read()
    filename = file.filename
    pdf_id = None

    if user:
        try:
            upsert_thread(thread_id, user["id"])
        except Exception:
            pass

        try:
            storage_path = storage_upload_pdf(user["id"], thread_id, filename, content_bytes)
            pdf_row = save_pdf_metadata(thread_id, user["id"], filename, storage_path)
            pdf_id = pdf_row.get("id")
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to store PDF: {str(exc)}")

    try:
        result = rag_process_pdf(content_bytes, thread_id, filename)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to process PDF: {str(exc)}")

    response = {
        "status": "success",
        "filename": filename,
        "thread_id": thread_id,
        "chunks": result.get("chunks", 0),
    }
    if pdf_id:
        response["pdf_id"] = pdf_id
    return response


# ===========================================================================
# Frontend Static Files
# ===========================================================================

@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


# Mount frontend directory for index.html, style.css, script.js, auth.css, auth.js
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    # Automatically select import path whether run from root or from backend folder
    app_target = "server:app" if os.path.exists("server.py") else "backend.server:app"
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app_target, host="127.0.0.1", port=port, reload=True)
