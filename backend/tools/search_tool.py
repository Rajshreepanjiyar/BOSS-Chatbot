from dotenv import load_dotenv
from langchain_tavily import TavilySearch
from langchain_core.tools import tool

load_dotenv()

# ------------------ Internal Tavily client -------------
_tavily = TavilySearch(
    max_results=4,
    topic="general"
)

# ------------------ Wrapper tool with simple schema -------------
@tool
def search_tool(query: str) -> str:
    """
    Search the internet for current information.

    Use this tool whenever the user asks about:
    - latest news
    - current events
    - weather
    - sports
    - stock prices
    - AI news
    - government announcements
    - information after your knowledge cutoff
    """
    return _tavily.invoke(query)
