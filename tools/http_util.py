"""Shared HTTP session with retry/backoff for all network tools."""

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

USER_AGENT = "cbct-free-fetch/1.0 (CBCT data aggregator; research use)"


def make_session(total_retries: int = 4, backoff_factor: float = 1.5) -> requests.Session:
    """Session that retries transient failures (429, 5xx) with exponential backoff."""
    session = requests.Session()
    retry = Retry(
        total=total_retries,
        backoff_factor=backoff_factor,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "HEAD"],
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({"User-Agent": USER_AGENT})
    return session


# Module-level shared session
SESSION = make_session()
