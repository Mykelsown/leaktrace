"""Per-licensee CSV fingerprinting with canary rows.

Every licensee gets the same real rows plus a few synthetic canary rows. The canary
rows are copied from real values in each column so they blend in, and one field
carries a token derived (HMAC) from the license id and the downloader's address.
The output is deterministic, so the same licensee always gets the same file hash.
"""

import csv
import hashlib
import hmac
import io
import random
import re

TOKEN_LEN = 8
_ID_HEADER = re.compile(r"(^|[^a-z])(id|ref|code|no|number|uuid)([^a-z]|$)")
_FIRST = ["amaka", "tunde", "chidi", "zainab", "femi", "ngozi", "bola", "ifeoma", "segun", "halima"]
_LAST = ["okafor", "adeyemi", "balogun", "eze", "musa", "nwosu", "bello", "ogunleye", "danjuma", "obi"]


def canary_token(secret: str, license_id: int, accessor: str) -> str:
    msg = f"{license_id}:{accessor.lower()}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()[:TOKEN_LEN]


def fingerprint_csv(content: bytes, token: str, canary_rows: int = 3) -> bytes:
    text = content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 2:
        raise ValueError("CSV needs a header row and at least one data row.")
    header, data = rows[0], rows[1:]
    rng = random.Random(token)  # deterministic per licensee

    marker_col = _marker_column(header)
    name_col = next((i for i, h in enumerate(header) if "name" in h.lower()), None)
    columns = [[r[c] for r in data if c < len(r)] for c in range(len(header))]
    # Key columns (id-like header, all values distinct, all contain digits) get fresh
    # values, so canary rows never duplicate a real key. Other columns copy real values.
    unique_cols = {
        c
        for c, vals in enumerate(columns)
        if _ID_HEADER.search(header[c].lower()) and len(set(vals)) == len(vals) > 1 and _has_digit(vals)
    }
    taken = {c: set(columns[c]) for c in unique_cols}

    canaries = []
    for i in range(canary_rows):
        row = [rng.choice(vals or [""]) for vals in columns]
        for c in unique_cols:
            row[c] = _fresh_like(row[c], taken[c], rng)
        name = None
        if name_col is not None and name_col != marker_col:
            # Synthetic person, unique per canary row, so no real customer is impersonated.
            name = f"{_FIRST[(rng.randrange(10) + i) % 10]} {_LAST[(rng.randrange(10) + 3 * i) % 10]}".title()
            row[name_col] = name
        row[marker_col] = _marker_value(header[marker_col], token, i, rng, name)
        canaries.append(row)

    out_rows = list(data)
    for row in canaries:
        out_rows.insert(rng.randint(1, len(out_rows)), row)

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(out_rows)
    return buf.getvalue().encode()


def find_tokens(content: bytes, tokens: list[str]) -> dict[str, int]:
    """Return {token: occurrences} for every known token present in the content."""
    text = content.decode("utf-8", errors="ignore").lower()
    found = {}
    for t in tokens:
        n = text.count(t.lower())
        if n:
            found[t] = n
    return found


def _marker_column(header: list[str]) -> int:
    for i, name in enumerate(header):
        if "email" in name.lower():
            return i
    for i, name in enumerate(header):
        if re.search(r"\b(id|ref|code)\b", name.lower()):
            return i
    return 0


def _marker_value(column: str, token: str, i: int, rng: random.Random, name: str | None = None) -> str:
    if "email" in column.lower():
        local = ".".join(re.findall(r"[a-z]+", name.lower())) if name else ""
        local = local or f"{rng.choice(_FIRST)}.{rng.choice(_LAST)}"
        return f"{local}.{token}@example.com"
    return f"ref-{token}-{i}"


def _has_digit(values: list[str]) -> bool:
    return all(any(ch.isdigit() for ch in v) for v in values)


def _fresh_like(template: str, taken: set[str], rng: random.Random) -> str:
    """Same shape as `template` (e.g. C-1004), digits re-rolled until unused."""
    for _ in range(50):
        candidate = "".join(str(rng.randint(0, 9)) if ch.isdigit() else ch for ch in template)
        if candidate not in taken:
            taken.add(candidate)
            return candidate
    candidate = f"{template}-{rng.randint(100, 999)}"
    taken.add(candidate)
    return candidate
