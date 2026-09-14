import os
import uuid
import io
from typing import Optional
from fastapi import FastAPI, File, UploadFile, Form, HTTPException, Header
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

app = FastAPI(title="XYZ AI Assistant API")

# Project root is one level above this file (backend/)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------------- Lazy Loading Helpers ----------------
def get_backend():
    from .langgraph_backend import chatbot, retrieve_all_threads, delete_thread
    return chatbot, retrieve_all_threads, delete_thread

def get_metadata():
    from . import chat_metadata
    return chat_metadata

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

@app.get("/api/threads")
def get_threads():
    """Retrieve all chat conversations with metadata."""
    meta = get_metadata()
    threads = meta.get_all_chat_metadata()
    return {"threads": threads}

@app.get("/api/threads/{thread_id}/messages")
def get_thread_messages(thread_id: str):
    """Retrieve all messages for a specific conversation thread."""
    meta = get_metadata()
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

        pdf_name = meta.get_pdf_name(thread_id)
        title = meta.get_chat_title(thread_id) or "New Chat"

        return {
            "thread_id": thread_id,
            "title": title,
            "pdf_name": pdf_name,
            "messages": formatted_messages
        }
    except Exception as e:
        return {
            "thread_id": thread_id,
            "title": "New Chat",
            "pdf_name": meta.get_pdf_name(thread_id),
            "messages": []
        }

from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
import json

@app.post("/api/chat/stream")
def chat_stream_endpoint(req: ChatRequest):
    """Stream response tokens in real-time using Server-Sent Events (SSE)."""
    meta = get_metadata()
    chatbot, _, _ = get_backend()
    from langchain_core.messages import HumanMessage, AIMessageChunk

    thread_id = req.thread_id or str(uuid.uuid4())
    meta.ensure_chat_exists(thread_id)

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

        # Generate title after response finishes if title doesn't exist
        title = meta.get_chat_title(thread_id)
        if not title and req.message:
            try:
                title = meta.generate_chat_title(req.message)
                meta.save_chat_title(thread_id, title)
            except Exception:
                title = req.message[:30] + "..."
                meta.save_chat_title(thread_id, title)

        end_payload = json.dumps({
            "done": True,
            "thread_id": thread_id,
            "title": title or "New Chat",
            "pdf_name": meta.get_pdf_name(thread_id)
        })
        yield f"data: {end_payload}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")

@app.post("/api/chat")
def chat_endpoint(req: ChatRequest):
    """Send a message to the chatbot (non-streaming fallback)."""
    meta = get_metadata()
    chatbot, _, _ = get_backend()
    from langchain_core.messages import HumanMessage, AIMessage

    thread_id = req.thread_id or str(uuid.uuid4())
    meta.ensure_chat_exists(thread_id)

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

    # Check if a title exists, if not generate one
    title = meta.get_chat_title(thread_id)
    if not title and req.message:
        try:
            title = meta.generate_chat_title(req.message)
            meta.save_chat_title(thread_id, title)
        except Exception:
            title = req.message[:30] + "..."
            meta.save_chat_title(thread_id, title)

    pdf_name = meta.get_pdf_name(thread_id)

    return {
        "thread_id": thread_id,
        "response": response_text,
        "title": title,
        "pdf_name": pdf_name
    }

@app.post("/api/upload_pdf")
async def upload_pdf(file: UploadFile = File(...), thread_id: Optional[str] = Form(None)):
    """Upload and process a PDF document for RAG."""
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    if not thread_id or thread_id == "null":
        thread_id = str(uuid.uuid4())
    
    meta = get_metadata()
    process_pdf_fn = get_rag()

    meta.ensure_chat_exists(thread_id)

    content_bytes = await file.read()
    wrapper = FileWrapper(content_bytes)

    try:
        res = process_pdf_fn(wrapper, thread_id)
        meta.save_pdf_name(thread_id, file.filename)
        return {
            "status": "success",
            "filename": file.filename,
            "thread_id": thread_id,
            "chunks": res.get("chunks", 0)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to process PDF: {str(e)}")

@app.delete("/api/threads/{thread_id}")
def remove_thread(thread_id: str):
    """Delete a conversation thread completely."""
    _, _, delete_thread_fn = get_backend()
    try:
        delete_thread_fn(thread_id)
        return {"status": "success", "thread_id": thread_id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# AUTH ENDPOINTS
# =============================================================================

def _extract_token(authorization: Optional[str]) -> Optional[str]:
    """Parse 'Bearer <token>' from the Authorization header."""
    if authorization and authorization.startswith("Bearer "):
        return authorization.split(" ", 1)[1].strip()
    return None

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
    print("Starting XYZ AI Assistant server...")
    uvicorn.run(app, host="127.0.0.1", port=5000)
