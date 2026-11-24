try:
    from .search_tool import search_tool
    from .calculator import calculator
    from .current_time_tool import current_time_tool
    from .rag import pdf_rag
except (ImportError, ValueError):
    from search_tool import search_tool
    from calculator import calculator
    from current_time_tool import current_time_tool
    from rag import pdf_rag


TOOLS = [
    search_tool,
    calculator,
    current_time_tool,
    pdf_rag,
]
