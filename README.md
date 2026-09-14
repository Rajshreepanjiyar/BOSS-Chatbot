<h1 align="center">
  <br>
  🤖 BOSS Chatbot
  <br>
</h1>

<p align="center">
  <strong>A powerful, full-stack AI assistant with LangGraph-powered reasoning, RAG document Q&A, real-time web search, and Supabase authentication.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10+-blue?logo=python&logoColor=white" />
  <img src="https://img.shields.io/badge/FastAPI-0.141-009688?logo=fastapi&logoColor=white" />
  <img src="https://img.shields.io/badge/LangGraph-1.2-orange?logo=langchain&logoColor=white" />
  <img src="https://img.shields.io/badge/Supabase-Auth-3ECF8E?logo=supabase&logoColor=white" />
  <img src="https://img.shields.io/badge/Groq-LLM-f55036?logo=groq&logoColor=white" />
  <img src="https://img.shields.io/badge/ZeroBounce-Email_Validation-4A90E2" />
</p>

---

## 📋 Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Tech Stack](#tech-stack)
- [Getting Started](#getting-started)
- [Environment Variables](#environment-variables)
- [API Reference](#api-reference)
- [Authentication Flow](#authentication-flow)
- [Tools](#tools)
- [RAG Pipeline](#rag-pipeline)
- [Security](#security)

---

## Overview

**BOSS Chatbot** is a production-ready AI assistant built with a FastAPI backend and a custom dark-themed frontend. It uses **LangGraph** to orchestrate an agentic reasoning loop that intelligently decides when to answer from its own knowledge, search the web, query an uploaded PDF, check the current time, or perform calculations.

Users can chat as a **guest** without any login, or create an account and access persistent **chat history** across sessions. Account creation is protected by a three-layer validation system: local email format checking, password strength enforcement, and **ZeroBounce email deliverability validation** — ensuring only real, valid inboxes can register.

---

## Features

### 🧠 AI & Reasoning
- **LangGraph agentic loop** — the LLM decides which tool to call (or none) based on the user's question.
- **Streaming responses** — answers stream token-by-token via Server-Sent Events (SSE).
- **Conversation memory** — full chat history is persisted per-thread using SQLite checkpointing.
- **Auto-generated chat titles** — Groq LLM generates a concise 3–6 word title from the first message.

### 🔧 Built-in Tools
| Tool | Trigger |
|---|---|
| 🔍 **Web Search** (Tavily) | Live news, weather, stocks, current events |
| 🕐 **Current Time** | Time & date queries for India, USA, UK, Australia |
| 🧮 **Calculator** | Basic arithmetic (add, sub, mul, div) |
| 📄 **PDF RAG** | Questions about an uploaded PDF document |

### 📄 Document Q&A (RAG)
- Upload any PDF per chat thread.
- Automatic chunking, FAISS vector indexing, and HuggingFace sentence-transformer embeddings.
- Context-grounded answers — strictly from the document.

### 🔐 Authentication
- **Guest mode** — full chatbot access without login.
- **Supabase Auth** — email + password account creation, login, and email verification.
- **Three-layer signup validation**: email format → password strength → ZeroBounce API.
- Session persistence via `sessionStorage`, logout button in sidebar.

### 🎨 Frontend
- Dark glassmorphism UI with ambient glow effects.
- Real-time streaming chat interface.
- Sidebar with chat history, new chat button, and per-thread delete.
- PDF attachment chip with processing status.
- Password eye-toggle on all password fields.
- Responsive and mobile-friendly.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                        Frontend (HTML/CSS/JS)                │
│  auth.js ─ session management, signup/login/logout          │
│  script.js ─ chat UI, streaming, PDF upload, history        │
└─────────────────────────┬───────────────────────────────────┘
                          │ HTTP / SSE
┌─────────────────────────▼───────────────────────────────────┐
│                    FastAPI Backend (server.py)               │
│                                                              │
│  /auth/signup  ──► email_validator.py ──► ZeroBounce API   │
│                     auth.py ──────────► Supabase Auth       │
│  /auth/login   ──► auth.py ──────────► Supabase Auth       │
│  /auth/logout  ──► auth.py                                  │
│  /api/chat/stream ─► langgraph_backend.py                   │
│  /api/upload_pdf ──► tools/rag.py                           │
│  /api/threads  ──► chat_metadata.py                         │
└──────────┬──────────────┬──────────────┬────────────────────┘
           │              │              │
    ┌──────▼──────┐  ┌────▼────┐  ┌─────▼─────┐
    │  LangGraph  │  │ SQLite  │  │  Supabase │
    │  + Groq LLM │  │chatbot.db│  │   Auth    │
    │  + Tools    │  └─────────┘  └───────────┘
    └──────┬──────┘
     ┌─────┴──────────────────────────────┐
     │           Tool Nodes               │
     │  search_tool  (Tavily)             │
     │  current_time_tool                 │
     │  calculator                        │
     │  pdf_rag ──► FAISS + HuggingFace  │
     └────────────────────────────────────┘
```

---

## Project Structure

```
Chatbot_Graph/
│
├── .env                        # Environment variables (not committed)
├── .gitignore
├── requirements.txt
├── chatbot.db                  # SQLite — LangGraph checkpoints + chat metadata
│
├── backend/
│   ├── __init__.py
│   ├── server.py               # FastAPI app, all routes
│   ├── auth.py                 # Signup / login / logout / token verification
│   ├── email_validator.py      # ZeroBounce email validation module
│   ├── supabase_client.py      # Supabase singleton client
│   ├── langgraph_backend.py    # LangGraph graph, LLM, checkpointer, thread management
│   ├── chat_metadata.py        # SQLite-backed chat titles, PDF names, timestamps
│   └── tools/
│       ├── __init__.py
│       ├── all_tools.py        # TOOLS list (imported by langgraph_backend)
│       ├── search_tool.py      # Tavily web search
│       ├── current_time_tool.py# Time/date by timezone
│       ├── calculator.py       # Basic arithmetic
│       └── rag.py              # PDF processing, FAISS indexing, pdf_rag tool
│
├── frontend/
│   ├── index.html              # Main app HTML (chatbot + auth overlay)
│   ├── style.css               # Chatbot UI styles (dark theme, glassmorphism)
│   ├── auth.css                # Authentication overlay styles
│   ├── script.js               # Chat logic, streaming, PDF upload, history
│   └── auth.js                 # Auth state, signup/login/logout, session storage
│
└── uploaded_docs/              # Per-thread PDF + FAISS index folders (not committed)
    └── <thread_id>/
        ├── document.pdf
        └── faiss_index/
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| **LLM** | Groq API (`openai/gpt-oss-120b`, `qwen/qwen3.6-27b`) |
| **Agent Framework** | LangGraph 1.2 (StateGraph, ToolNode, tools_condition) |
| **Web Framework** | FastAPI 0.141 + Uvicorn |
| **Authentication** | Supabase Auth (JWT, email verification) |
| **Email Validation** | ZeroBounce API v2 |
| **Embeddings** | HuggingFace `sentence-transformers/all-MiniLM-L6-v2` |
| **Vector Store** | FAISS (local, per-thread) |
| **Web Search** | Tavily Search API |
| **Chat Persistence** | SQLite via LangGraph `SqliteSaver` |
| **Frontend** | Vanilla HTML + CSS + JavaScript |
| **Streaming** | Server-Sent Events (SSE) |
| **PDF Parsing** | LangChain `PyPDFLoader` |

---

## Getting Started

### Prerequisites

- Python 3.10+
- A [Supabase](https://supabase.com) project with **email auth enabled**
- A [Groq](https://console.groq.com) API key
- A [Tavily](https://tavily.com) API key
- A [ZeroBounce](https://zerobounce.net) API key
- (Optional) A [LangSmith](https://smith.langchain.com) project for tracing

### Installation

```bash
# 1. Clone the repository
git clone <your-repo-url>
cd "Chatbot_Graph"

# 2. Create and activate virtual environment
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # macOS/Linux

# 3. Install dependencies
pip install -r requirements.txt

# 4. Create your .env file (see Environment Variables below)
cp .env.example .env
# Edit .env and fill in your API keys

# 5. Start the server
python -m uvicorn backend.server:app --host 127.0.0.1 --port 5000 --reload
```

Then open **http://127.0.0.1:5000** in your browser.

---

## Environment Variables

Create a `.env` file in the project root with the following keys:

```env
# Groq LLM
GROQ_API_KEY=your_groq_api_key_here

# Supabase Auth
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_KEY=your_supabase_anon_key_here

# ZeroBounce Email Validation
ZEROBOUNCE_API_KEY=your_zerobounce_api_key_here

# Tavily Web Search
TAVILY_API_KEY=your_tavily_api_key_here

# LangSmith Tracing (optional)
LANGSMITH_API_KEY=your_langsmith_api_key_here
LANGCHAIN_TRACING=true
LANGCHAIN_ENDPOINT=https://api.smith.langchain.com
LANGCHAIN_PROJECT=boss_chatbot
```

> ⚠️ **Never commit `.env` to version control.** It is listed in `.gitignore`.

---

## API Reference

### Chat

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/chat/stream` | Stream chat response (SSE) |
| `POST` | `/api/chat` | Non-streaming chat response |
| `GET` | `/api/threads` | Get all conversation threads |
| `GET` | `/api/threads/{thread_id}/messages` | Get all messages in a thread |
| `DELETE` | `/api/threads/{thread_id}` | Delete a thread + its PDF/FAISS data |

### Documents

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/upload_pdf` | Upload and index a PDF document |

### Authentication

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/auth/signup` | Register (email → password → ZeroBounce → Supabase) |
| `POST` | `/auth/login` | Login, returns `access_token` + `refresh_token` |
| `POST` | `/auth/logout` | Invalidate server-side session |
| `GET` | `/auth/me` | Verify JWT, return user info |

---

## Authentication Flow

```
User enters Email + Password
         │
         ▼
[1] LOCAL EMAIL FORMAT VALIDATION
    ✗ Spaces inside/around email → rejected immediately
    ✗ Invalid format (no @, no TLD) → rejected immediately
         │
         ▼
[2] PASSWORD STRENGTH VALIDATION
    ✗ Less than 6 characters → rejected
    ✗ Missing uppercase letter → rejected
    ✗ Missing lowercase letter → rejected
    ✗ Missing number → rejected
    ✗ Missing special character → rejected
         │
         ▼
[3] ZEROBOUNCE EMAIL VALIDATION (backend only, API key never exposed)
    ✗ invalid / spamtrap / abuse / do_not_mail → rejected
    ✗ catch-all / unknown / API error → rejected
    ✓ valid → proceed
         │
         ▼
[4] SUPABASE SIGNUP (only reached if all 3 above pass)
         │
         ▼
[5] SUPABASE EMAIL VERIFICATION SENT
         │
         ▼
[6] User verifies email → can now log in
```

---

## Tools

BOSS Chatbot's LangGraph agent has access to four tools. The LLM selects the appropriate tool automatically based on the user's message.

### 🔍 `search_tool`
- Powered by **Tavily Search API** (up to 4 results)
- Used for: live news, weather, sports scores, stock prices, current events

### 🕐 `current_time_tool`
- Returns current date and time for a given location
- Supported locations: **India, USA, UK, Australia**

### 🧮 `calculator`
- Basic arithmetic: **add, sub, mul, div**
- Triggered when the user asks for a calculation

### 📄 `pdf_rag`
- Retrieves relevant chunks from the thread's uploaded PDF via FAISS
- Uses `sentence-transformers/all-MiniLM-L6-v2` for embeddings
- Answers are grounded strictly to document content

---

## RAG Pipeline

When a PDF is uploaded to a chat thread:

1. **Save** — PDF stored at `uploaded_docs/<thread_id>/document.pdf`
2. **Parse** — `PyPDFLoader` extracts text from all pages
3. **Chunk** — `RecursiveCharacterTextSplitter` splits into 1000-char chunks with 200-char overlap
4. **Embed** — HuggingFace `all-MiniLM-L6-v2` generates vector embeddings
5. **Index** — FAISS index saved locally at `uploaded_docs/<thread_id>/faiss_index/`
6. **Retrieve** — Top 4 most relevant chunks retrieved per question
7. **Answer** — Groq LLM (`qwen/qwen3.6-27b`) generates a grounded answer

Thread deletion removes the PDF, FAISS index, checkpoint rows, and metadata.

---

## Security

| Concern | How it's handled |
|---|---|
| **API keys** | All keys in `.env`, never exposed to frontend |
| **ZeroBounce key** | Backend-only; never in JS, HTML, or responses |
| **Supabase key** | Anon/publishable key only; RLS enforced in Supabase dashboard |
| **JWT** | Verified server-side on every protected request via `supabase.auth.get_user()` |
| **Session storage** | Auth session stored in browser `sessionStorage` (cleared on tab close) |
| **Password storage** | Passwords are **never stored** in our database — Supabase Auth manages them |
| **Email validation** | ZeroBounce checks deliverability before any Supabase account is created |
| **Input sanitization** | Frontend HTML-escapes all user-supplied content before DOM insertion |

---

## License

This project is private. All rights reserved.
