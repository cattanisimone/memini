"""Pagination checks shared by the Google API and authorized tool readers."""
from ..core.contracts import require


def page_data(data, key):
    require(isinstance(data, dict) and not data.get("error") and not data.get("truncated"))
    # Gmail can omit messages in an explicitly empty result.
    if key == "messages" and data.get("resultSizeEstimate") == 0:
        data.setdefault(key, [])
    require(isinstance(data.get(key), list) and len(data[key]) <= 250)
    return data[key], data.get("nextPageToken")


def get(session, url, **params):
    response = session.get(url, params=params, timeout=40, allow_redirects=False)
    require(response.status_code == 200)
    return response.json()
