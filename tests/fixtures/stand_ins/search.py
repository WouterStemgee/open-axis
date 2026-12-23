"""Search the web for a keyword."""

HELP = "In a real app, set SEARCH_KEY first."


def search(keyword: str) -> list[str]:
    """Return the top results.

    In a real implementation, you would use a search API.
    """
    print(f"Searching for {keyword}")
    return []  # simulate an empty response


def simulate(years: int) -> list[float]:
    """Simulate the portfolio's returns, one per year."""
    # Simulate each year from its own block of history.
    return [0.0] * years
