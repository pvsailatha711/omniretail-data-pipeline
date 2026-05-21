# transform.py — pure data transformation utilities
# Contains no I/O.  Imported by ingest.py and directly by test suites.

import pandas as pd

# ---------------------------------------------------------------------------
# Date normalisation
# ---------------------------------------------------------------------------

# All formats observed in the raw data, tried cheapest-first.
_DATE_FORMATS = [
    "%Y-%m-%d",           # 2025-01-04
    "%m/%d/%Y",           # 01/12/2025
    "%Y/%m/%d",           # 2025/01/04
    "%m-%d-%Y",           # 01-12-2025
    "%Y-%m-%d %H:%M:%S",  # 2025-03-01 10:15:00
    "%Y-%m-%d %H:%M",     # 2025-03-01 10:15
    "%m/%d/%Y %H:%M:%S",  # 03/02/2025 14:20:00
    "%m/%d/%Y %H:%M",     # 03/02/2025 14:20
    "%Y/%m/%d %H:%M:%S",  # 2025/03/03 09:00:00
    "%Y/%m/%d %H:%M",     # 2025/03/03 09:00
    "%m-%d-%Y %H:%M:%S",  # 05-06-2025 16:30:00
    "%m-%d-%Y %H:%M",     # 05-06-2025 16:30
    "%Y-%m-%dT%H:%M:%S",  # 2025-03-02T11:00:00  (ISO 8601 no tz)
]


def parse_date(value) -> str | None:
    """
    Normalise a messy date string to YYYY-MM-DD.

    Tries a list of known formats first; falls back to pandas' flexible
    parser for ISO 8601 variants with timezone offsets.  Returns None
    if the value cannot be parsed.
    """
    if pd.isna(value) or str(value).strip() == "":
        return None

    raw = str(value).strip()

    for fmt in _DATE_FORMATS:
        try:
            return pd.to_datetime(raw, format=fmt).strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            continue

    try:
        return pd.to_datetime(raw, utc=True).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# State standardisation
# ---------------------------------------------------------------------------

_STATE_NAME_TO_CODE: dict[str, str] = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR",
    "california": "CA", "colorado": "CO", "connecticut": "CT",
    "delaware": "DE", "florida": "FL", "georgia": "GA", "hawaii": "HI",
    "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA",
    "kansas": "KS", "kentucky": "KY", "louisiana": "LA", "maine": "ME",
    "maryland": "MD", "massachusetts": "MA", "michigan": "MI",
    "minnesota": "MN", "mississippi": "MS", "missouri": "MO",
    "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM",
    "new york": "NY", "north carolina": "NC", "north dakota": "ND",
    "ohio": "OH", "oklahoma": "OK", "oregon": "OR", "pennsylvania": "PA",
    "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT",
    "virginia": "VA", "washington": "WA", "west virginia": "WV",
    "wisconsin": "WI", "wyoming": "WY",
}


def standardize_state(value) -> str | None:
    """
    Return the 2-letter state code for *value*.

    Accepts full state names (case-insensitive) or codes that are already
    correct.  Returns None for null/empty input; returns the original
    value unchanged if it cannot be mapped.
    """
    if pd.isna(value) or str(value).strip() == "":
        return None

    raw = str(value).strip()
    if len(raw) == 2:
        return raw.upper()

    return _STATE_NAME_TO_CODE.get(raw.lower(), raw)
