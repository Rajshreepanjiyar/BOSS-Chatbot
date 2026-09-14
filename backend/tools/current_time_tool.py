from datetime import datetime
import pytz
from langchain_core.tools import tool


@tool
def current_time_tool(location: str = "India") -> str:
    """
    Get the current date and time for a location.

    Supported locations:
    - India
    - USA
    - UK
    - Australia
    """

    timezone_map = {
        "india": "Asia/Kolkata",
        "usa": "America/New_York",
        "uk": "Europe/London",
        "australia": "Australia/Sydney"
    }

    tz_name = timezone_map.get(
        location.lower(),
        "Asia/Kolkata"
    )

    tz = pytz.timezone(tz_name)

    current_time = datetime.now(tz)

    return (
        f"Current date: {current_time.strftime('%d-%m-%Y')}\n"
        f"Current time: {current_time.strftime('%I:%M:%S %p')}\n"
        f"Timezone: {tz_name}"
    )
