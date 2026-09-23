import os
import re
import tempfile

from dotenv import load_dotenv

from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import FAISS
from langchain_community.embeddings import HuggingFaceInferenceAPIEmbeddings

from langchain_groq import ChatGroq
from langchain_core.prompts import PromptTemplate
from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig

load_dotenv()

# -----------------------------
# Configuration
# -----------------------------

# Uses HuggingFace Inference API (free) instead of loading the model locally.
# This avoids consuming ~400MB of RAM on the 512MB Render free tier.
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
LLM_MODEL = "openai/gpt-oss-120b"

BASE_DIR = os.path.dirname(
    os.path.dirname(
        os.path.abspath(__file__)
    )
)

# Local cache folder: uploaded_docs/{thread_id}/
# - PDFs are cached here temporarily for embedding.
# - The merged FAISS index is stored at uploaded_docs/{thread_id}/faiss_index
# - This folder is ephemeral — it can be lost on restart and will be rebuilt
#   automatically from Supabase Storage on the next RAG query.
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploaded_docs")

# -----------------------------
# Embeddings (lazy-loaded, API-based — no local model download)
# -----------------------------

_embeddings = None


def get_embeddings():
    """Return a HuggingFace Inference API embeddings client.

    Uses the free legacy Inference API endpoint (api-inference.huggingface.co),
    NOT the new paid Inference Providers router (router.huggingface.co).

    Requires HUGGINGFACEHUB_API_TOKEN in environment variables.
    Get a free token at https://huggingface.co/settings/tokens
    """
    global _embeddings
    if _embeddings is None:
        hf_token = os.getenv("HUGGINGFACEHUB_API_TOKEN")
        if not hf_token:
            raise RuntimeError(
                "HUGGINGFACEHUB_API_TOKEN is not set.\n"
                "Get a free token at https://huggingface.co/settings/tokens\n"
                "Then add it to your Render environment variables."
            )
        # HuggingFaceInferenceAPIEmbeddings uses the FREE legacy endpoint:
        # https://api-inference.huggingface.co  (not the paid router)
        _embeddings = HuggingFaceInferenceAPIEmbeddings(
            model_name=EMBEDDING_MODEL,
            api_key=hf_token,
        )
    return _embeddings

# -----------------------------
# LLM (lazy-loaded)
# -----------------------------

_llm = None


def get_llm():
    global _llm
    if _llm is None:
        _llm = ChatGroq(model=LLM_MODEL, temperature=0)
    return _llm


# -----------------------------
# PDF Processing
# -----------------------------

def process_pdf(file_bytes: bytes, thread_id: str, filename: str) -> dict:
    """
    Process a PDF and merge its chunks into the thread's FAISS index.

    Accepts raw PDF bytes and a filename.  Saves the PDF to the local
    cache folder, embeds it, and merges the new vectors into the existing
    FAISS index for this thread (creating one if it does not yet exist).

    This allows multiple PDFs to be added to the same thread — each
    subsequent upload grows the shared FAISS index.

    Returns: {"status": "success", "chunks": <int>}
    """
    thread_folder = os.path.join(UPLOAD_FOLDER, thread_id)
    os.makedirs(thread_folder, exist_ok=True)

    # Save locally (use filename to avoid overwriting other PDFs)
    safe_name = os.path.basename(filename)
    pdf_path = os.path.join(thread_folder, safe_name)
    with open(pdf_path, "wb") as f:
        f.write(file_bytes)

    loader = PyPDFLoader(pdf_path)
    documents = loader.load()

    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
    chunks = splitter.split_documents(documents)

    faiss_path = os.path.join(thread_folder, "faiss_index")

    if os.path.exists(faiss_path):
        # Merge into existing FAISS index
        existing = FAISS.load_local(
            faiss_path,
            get_embeddings(),
            allow_dangerous_deserialization=True,
        )
        new_store = FAISS.from_documents(chunks, get_embeddings())
        existing.merge_from(new_store)
        existing.save_local(faiss_path)
    else:
        # Create a fresh FAISS index for this thread
        vectorstore = FAISS.from_documents(chunks, get_embeddings())
        vectorstore.save_local(faiss_path)

    return {"status": "success", "chunks": len(chunks)}


# -----------------------------
# Rebuild FAISS from Supabase Storage
# -----------------------------

def rebuild_faiss_from_storage(thread_id: str) -> bool:
    """
    Download all PDFs for *thread_id* from Supabase Storage and rebuild
    the local FAISS index.

    Called automatically by ``get_retriever`` when the local index is
    missing (e.g., after a backend restart).

    Returns True if at least one PDF was processed, False otherwise.
    """
    try:
        from ..supabase_pdf_metadata import get_thread_pdfs
        from ..supabase_storage import download_pdf
    except ImportError:
        # Fallback for non-package execution contexts
        import sys
        sys.path.insert(0, BASE_DIR)
        from backend.supabase_pdf_metadata import get_thread_pdfs
        from backend.supabase_storage import download_pdf

    pdfs = get_thread_pdfs(thread_id)
    if not pdfs:
        return False

    thread_folder = os.path.join(UPLOAD_FOLDER, thread_id)
    os.makedirs(thread_folder, exist_ok=True)
    faiss_path = os.path.join(thread_folder, "faiss_index")

    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
    merged_store = None

    for pdf_row in pdfs:
        storage_path = pdf_row.get("storage_path")
        file_name = pdf_row.get("file_name", "document.pdf")
        if not storage_path:
            continue

        try:
            file_bytes = download_pdf(storage_path)
        except Exception:
            continue  # Skip missing/inaccessible files

        # Write to a temp file so PyPDFLoader can process it
        safe_name = os.path.basename(file_name)
        local_path = os.path.join(thread_folder, safe_name)
        with open(local_path, "wb") as f:
            f.write(file_bytes)

        try:
            loader = PyPDFLoader(local_path)
            docs = loader.load()
            chunks = splitter.split_documents(docs)
            new_store = FAISS.from_documents(chunks, get_embeddings())

            if merged_store is None:
                merged_store = new_store
            else:
                merged_store.merge_from(new_store)
        except Exception:
            continue  # Skip corrupted PDFs

    if merged_store is not None:
        merged_store.save_local(faiss_path)
        return True

    return False


# -----------------------------
# Load Retriever
# -----------------------------

def get_retriever(thread_id: str):
    """
    Return a FAISS retriever for *thread_id*.

    Checks for a local FAISS index first.  If missing (e.g., after a
    backend restart), attempts to rebuild it from Supabase Storage
    automatically before returning the retriever.

    Returns None if no PDFs have been uploaded for this thread.
    """
    faiss_path = os.path.join(UPLOAD_FOLDER, thread_id, "faiss_index")

    if not os.path.exists(faiss_path):
        # Attempt to rebuild from Supabase Storage
        rebuilt = rebuild_faiss_from_storage(thread_id)
        if not rebuilt:
            return None

    try:
        vectorstore = FAISS.load_local(
            faiss_path,
            get_embeddings(),
            allow_dangerous_deserialization=True,
        )
        return vectorstore.as_retriever(search_kwargs={"k": 4})
    except Exception:
        return None


# -----------------------------
# Ask PDF
# -----------------------------

def clean_reasoning_output(text: str) -> str:
    """Removes chain-of-thought / thinking process metadata from LLM output."""
    if not isinstance(text, str):
        return text

    # 1. Remove standard <think>...</think> tags
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)

    # 2. Handle "Here's a thinking process:" preambles emitted by reasoning models
    if "Here's a thinking process:" in text:
        parts = text.split("Here's a thinking process:")
        after_think = parts[-1]

        lines = [line.strip() for line in after_think.splitlines() if line.strip()]

        cot_prefixes = (
            "Analyze User Input",
            "Role:",
            "Constraint:",
            "Context:",
            "Question:",
            "Identify Key Information",
            "The document is clearly",
            "Formulate Answer",
            "Must be derived",
            "Draft:",
            "Check against",
            "Refine Answer",
            "Keep it direct",
            "Self-Correction",
            "Output matches",
            "Proceed",
            "[Done]",
            "[Output",
            "Final Check"
        )

        clean_lines = []
        for line in lines:
            if any(line.startswith(prefix) for prefix in cot_prefixes):
                continue
            if line.startswith('"This document is a resume/CV') and line.endswith('..."'):
                continue
            clean_lines.append(line)

        if clean_lines:
            text = "\n\n".join(clean_lines)
        else:
            text = lines[-1] if lines else after_think

    return text.strip()


def ask_pdf(question: str, thread_id: str) -> str:
    retriever = get_retriever(thread_id)

    if retriever is None:
        return (
            "No PDF is attached to this "
            "conversation. Please upload "
            "a PDF first."
        )

    docs = retriever.invoke(question)
    context = "\n\n".join(doc.page_content for doc in docs)

    prompt = PromptTemplate.from_template(
        """
You are a helpful PDF assistant.

Answer ONLY from the provided context.
Do NOT include any internal thoughts, reasoning steps, or thinking process in your output. Provide ONLY the final answer directly.

If the answer is not available in the context,
say:

"I could not find that information in the document."

Context:
{context}

Question:
{question}

Answer:
"""
    )

    final_prompt = prompt.format(context=context, question=question)
    response = get_llm().invoke(final_prompt)
    raw_content = response.content if hasattr(response, "content") else str(response)
    return clean_reasoning_output(raw_content)


# -----------------------------
# LangGraph tool
# -----------------------------

@tool
def pdf_rag(question: str, config: RunnableConfig) -> str:
    """
    Answer questions from the PDF(s) attached to the current chat.
    Supports multiple PDFs — all uploaded documents are searched together.
    """
    thread_id = config.get("configurable", {}).get("thread_id", "")
    return ask_pdf(question=question, thread_id=thread_id)