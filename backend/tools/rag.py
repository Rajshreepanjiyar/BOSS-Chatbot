"""
tools/rag.py
------------
RAG pipeline for PDF question-answering using FAISS vector indexing.
- Supports multi-PDF uploads per conversation thread (vectors are merged).
- Automatically rebuilds local FAISS index from Supabase Storage on cache miss.
- Embeddings use the HuggingFace Inference API (no local model / no torch needed).
"""

from __future__ import annotations
import os
import re
from typing import List
from dotenv import load_dotenv

from langchain_core.embeddings import Embeddings
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import FAISS
from langchain_groq import ChatGroq
from langchain_core.prompts import PromptTemplate
from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig

load_dotenv()

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
LLM_MODEL = "openai/gpt-oss-120b"

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploaded_docs")

_embeddings = None
_llm = None


# ---------------------------------------------------------------------------
# Custom Embeddings: HuggingFace Inference API via huggingface_hub
# ---------------------------------------------------------------------------

class _HFInferenceEmbeddings(Embeddings):
    """
    Thin LangChain-compatible embeddings wrapper around huggingface_hub.InferenceClient.
    Uses the HuggingFace Inference API — no torch / sentence-transformers required.
    Produces 384-dimensional vectors (all-MiniLM-L6-v2), compatible with existing FAISS indexes.
    """

    def __init__(self, model: str, token: str):
        from huggingface_hub import InferenceClient
        self._client = InferenceClient(model=model, token=token)
        self._model = model

    def _embed(self, text: str) -> List[float]:
        result = self._client.feature_extraction(text)
        # feature_extraction can return nested list [[...]] or flat list [...]
        if isinstance(result, list) and len(result) > 0 and isinstance(result[0], list):
            return result[0]
        return list(result)

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> List[float]:
        return self._embed(text)


def get_embeddings() -> Embeddings:
    """
    Return the embeddings singleton.

    - Production (Render): HUGGINGFACEHUB_API_TOKEN is set → uses HuggingFace Inference API.
      No torch / sentence-transformers needed.
    - Local dev: token not set → falls back to HuggingFaceEmbeddings (local model via venv).
    """
    global _embeddings
    if _embeddings is None:
        hf_token = os.getenv("HUGGINGFACEHUB_API_TOKEN")
        if hf_token:
            _embeddings = _HFInferenceEmbeddings(model=EMBEDDING_MODEL, token=hf_token)
        else:
            # Local fallback: requires sentence-transformers + torch in the venv.
            from langchain_huggingface import HuggingFaceEmbeddings
            _embeddings = HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL)
    return _embeddings


def get_llm():
    """Return ChatGroq client singleton for RAG answering."""
    global _llm
    if _llm is None:
        _llm = ChatGroq(model=LLM_MODEL, temperature=0)
    return _llm


# ---------------------------------------------------------------------------
# PDF Processing & Indexing
# ---------------------------------------------------------------------------

def process_pdf(file_bytes: bytes, thread_id: str, filename: str) -> dict:
    """
    Save PDF locally, extract text, chunk, embed, and merge into thread's FAISS index.
    Supports multiple PDFs per thread by merging vector stores.
    """
    thread_folder = os.path.join(UPLOAD_FOLDER, thread_id)
    os.makedirs(thread_folder, exist_ok=True)

    safe_name = os.path.basename(filename)
    pdf_path = os.path.join(thread_folder, safe_name)
    with open(pdf_path, "wb") as f:
        f.write(file_bytes)

    loader = PyPDFLoader(pdf_path)
    documents = loader.load()

    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
    chunks = splitter.split_documents(documents)

    if not chunks:
        raise ValueError("Could not extract readable text from PDF. Please ensure it is not an image-only scan.")

    faiss_path = os.path.join(thread_folder, "faiss_index")
    embedder = get_embeddings()

    if os.path.exists(faiss_path):
        existing = FAISS.load_local(faiss_path, embedder, allow_dangerous_deserialization=True)
        new_store = FAISS.from_documents(chunks, embedder)
        existing.merge_from(new_store)
        existing.save_local(faiss_path)
    else:
        store = FAISS.from_documents(chunks, embedder)
        store.save_local(faiss_path)

    return {"status": "success", "chunks": len(chunks)}


def rebuild_faiss_from_storage(thread_id: str) -> bool:
    """Download PDFs from Supabase Storage and rebuild local FAISS index on server restart."""
    try:
        from ..supabase_pdf_metadata import get_thread_pdfs
        from ..supabase_storage import download_pdf
    except (ImportError, ValueError):
        try:
            from backend.supabase_pdf_metadata import get_thread_pdfs
            from backend.supabase_storage import download_pdf
        except (ImportError, ValueError):
            from supabase_pdf_metadata import get_thread_pdfs
            from supabase_storage import download_pdf

    pdfs = get_thread_pdfs(thread_id)
    if not pdfs:
        return False

    thread_folder = os.path.join(UPLOAD_FOLDER, thread_id)
    os.makedirs(thread_folder, exist_ok=True)
    faiss_path = os.path.join(thread_folder, "faiss_index")

    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
    embedder = get_embeddings()
    merged_store = None

    for pdf_row in pdfs:
        storage_path = pdf_row.get("storage_path")
        file_name = pdf_row.get("file_name", "document.pdf")
        if not storage_path:
            continue

        try:
            file_bytes = download_pdf(storage_path)
        except Exception:
            continue

        safe_name = os.path.basename(file_name)
        local_path = os.path.join(thread_folder, safe_name)
        with open(local_path, "wb") as f:
            f.write(file_bytes)

        try:
            loader = PyPDFLoader(local_path)
            docs = loader.load()
            chunks = splitter.split_documents(docs)
            new_store = FAISS.from_documents(chunks, embedder)

            if merged_store is None:
                merged_store = new_store
            else:
                merged_store.merge_from(new_store)
        except Exception:
            continue

    if merged_store is not None:
        merged_store.save_local(faiss_path)
        return True

    return False


def get_retriever(thread_id: str):
    """Return FAISS retriever for thread, attempting rebuild from storage if cache is empty."""
    faiss_path = os.path.join(UPLOAD_FOLDER, thread_id, "faiss_index")

    if not os.path.exists(faiss_path):
        if not rebuild_faiss_from_storage(thread_id):
            return None

    try:
        store = FAISS.load_local(faiss_path, get_embeddings(), allow_dangerous_deserialization=True)
        return store.as_retriever(search_kwargs={"k": 4})
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Question Answering & LangGraph Tool
# ---------------------------------------------------------------------------

def clean_reasoning_output(text: str) -> str:
    """Strip chain-of-thought and thinking tokens from reasoning LLMs."""
    if not isinstance(text, str):
        return text

    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)

    if "Here's a thinking process:" in text:
        parts = text.split("Here's a thinking process:")
        after_think = parts[-1]
        lines = [line.strip() for line in after_think.splitlines() if line.strip()]

        cot_prefixes = (
            "Analyze User Input", "Role:", "Constraint:", "Context:", "Question:",
            "Identify Key Information", "The document is clearly", "Formulate Answer",
            "Must be derived", "Draft:", "Check against", "Refine Answer", "Keep it direct",
            "Self-Correction", "Output matches", "Proceed", "[Done]", "[Output", "Final Check"
        )
        clean_lines = [l for l in lines if not any(l.startswith(p) for p in cot_prefixes)]
        text = "\n\n".join(clean_lines) if clean_lines else (lines[-1] if lines else after_think)

    return text.strip()


def ask_pdf(question: str, thread_id: str) -> str:
    """Retrieve relevant chunks and generate answer using context."""
    retriever = get_retriever(thread_id)
    if retriever is None:
        return "No PDF is attached to this conversation. Please upload a PDF first."

    docs = retriever.invoke(question)
    context = "\n\n".join(doc.page_content for doc in docs)

    prompt = PromptTemplate.from_template(
        """You are a helpful PDF assistant.
Answer ONLY from the provided context. Do NOT include any internal thoughts or reasoning steps.
If the answer is not in the context, say: "I could not find that information in the document."

Context:
{context}

Question:
{question}

Answer:"""
    )
    response = get_llm().invoke(prompt.format(context=context, question=question))
    raw = getattr(response, "content", str(response))
    return clean_reasoning_output(raw)


@tool
def pdf_rag(question: str, config: RunnableConfig) -> str:
    """Answer questions from the PDF(s) attached to the current conversation thread."""
    thread_id = config.get("configurable", {}).get("thread_id", "")
    return ask_pdf(question=question, thread_id=thread_id)
