import os
from dotenv import load_dotenv

from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import FAISS
from langchain_huggingface import HuggingFaceEmbeddings

from langchain_groq import ChatGroq
from langchain_core.prompts import PromptTemplate
from langchain_core.tools import tool

load_dotenv()

# -----------------------------
# Configuration
# -----------------------------

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

LLM_MODEL = "openai/gpt-oss-120b"

BASE_DIR = os.path.dirname(
    os.path.dirname(
        os.path.abspath(__file__)
    )
)

UPLOAD_FOLDER = os.path.join(
    BASE_DIR,
    "uploaded_docs"
)
# -----------------------------
# Embeddings (lazy-loaded)
# -----------------------------

_embeddings = None

def get_embeddings():
    global _embeddings
    if _embeddings is None:
        _embeddings = HuggingFaceEmbeddings(
            model_name=EMBEDDING_MODEL
        )
    return _embeddings

# -----------------------------
# LLM (lazy-loaded)
# -----------------------------

_llm = None

def get_llm():
    global _llm
    if _llm is None:
        _llm = ChatGroq(
            model=LLM_MODEL,
            temperature=0
        )
    return _llm

# -----------------------------
# PDF Processing
# -----------------------------


def process_pdf(uploaded_file, thread_id):
    """
    Save PDF
    Create embeddings
    Create FAISS index
    Persist to disk
    """

    thread_folder = os.path.join(
        UPLOAD_FOLDER,
        thread_id
    )

    os.makedirs(
        thread_folder,
        exist_ok=True
    )

    pdf_path = os.path.join(
        thread_folder,
        "document.pdf"
    )

    with open(pdf_path, "wb") as f:
        f.write(uploaded_file.getbuffer())

    loader = PyPDFLoader(pdf_path)

    documents = loader.load()

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=200
    )

    chunks = splitter.split_documents(
        documents
    )

    vectorstore = FAISS.from_documents(
        chunks,
        get_embeddings()
    )

    faiss_path = os.path.join(
        thread_folder,
        "faiss_index"
    )

    vectorstore.save_local(
        faiss_path
    )

    return {
        "status": "success",
        "chunks": len(chunks)
    }


# -----------------------------
# Load Retriever
# -----------------------------

def get_retriever(thread_id):

    faiss_path = os.path.join(
        UPLOAD_FOLDER,
        thread_id,
        "faiss_index"
    )

    if not os.path.exists(faiss_path):
        return None

    vectorstore = FAISS.load_local(
        faiss_path,
        get_embeddings(),
        allow_dangerous_deserialization=True
    )

    return vectorstore.as_retriever(
        search_kwargs={"k": 4}
    )

# -----------------------------
# Ask PDF
# -----------------------------


import re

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

def ask_pdf(question, thread_id):

    retriever = get_retriever(
        thread_id
    )

    if retriever is None:
        return (
            "No PDF is attached to this "
            "conversation. Please upload "
            "a PDF first."
        )

    docs = retriever.invoke(
        question
    )

    context = "\n\n".join(
        doc.page_content
        for doc in docs
    )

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

    final_prompt = prompt.format(
        context=context,
        question=question
    )

    response = get_llm().invoke(
        final_prompt
    )

    raw_content = response.content if hasattr(response, "content") else str(response)
    return clean_reasoning_output(raw_content)

from langchain_core.runnables import RunnableConfig


@tool
def pdf_rag(
    question: str,
    config: RunnableConfig
) -> str:
    """
    Answer questions from the PDF attached to the current chat.
    """
    thread_id = config.get("configurable", {}).get(
        "thread_id", ""
    )
    return ask_pdf(
        question=question,
        thread_id=thread_id
    )