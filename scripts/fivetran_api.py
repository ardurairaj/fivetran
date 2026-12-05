"""Tiny Fivetran REST client using only the Python standard library.

Credentials come from the environment (set them as CI secrets, never in files):
  FIVETRAN_API_KEY, FIVETRAN_API_SECRET
Optional: FIVETRAN_BASE_URL (defaults to https://api.fivetran.com/v1; used by the tests).
"""
import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request


class FivetranError(Exception):
    def __init__(self, status: int, message: str, body=None):
        super().__init__(message)
        self.status = status
        self.body = body


def base_url() -> str:
    return os.environ.get("FIVETRAN_BASE_URL", "https://api.fivetran.com/v1")


def seg(value: str) -> str:
    """URL-encode one path segment. Names are case-sensitive, so never change their case."""
    return urllib.parse.quote(value, safe="")


def _detail(body) -> str:
    if not body:
        return ""
    if isinstance(body, dict) and isinstance(body.get("message"), str):
        return body["message"]
    try:
        return json.dumps(body)
    except (TypeError, ValueError):
        return str(body)


def explain(status: int, body, context: str = "") -> str:
    tail = f" Details: {_detail(body)}" if _detail(body) else ""
    if status == 401:
        return "Fivetran rejected the API key or secret (401)." + tail
    if status == 403:
        return "Not permitted (403). The Fivetran key's role may not cover this connection." + tail
    if status == 404:
        return ("Not found (404). Names are case-sensitive. Right after a connection is created, "
                "schemas are not available until its first sync or setup test.") + tail
    if status == 409:
        return "A sync is already running for this connection (409). Try again when it finishes." + tail
    if status == 400 and context == "resync":
        return "Fivetran rejected the resync (400). This connector may not support table-level resync." + tail
    return f"Request failed ({status})." + tail


def call(method: str, path: str, body=None, accept: str = "application/json", context: str = "") -> dict:
    key = os.environ.get("FIVETRAN_API_KEY")
    secret = os.environ.get("FIVETRAN_API_SECRET")
    if not key or not secret:
        raise SystemExit("Set FIVETRAN_API_KEY and FIVETRAN_API_SECRET in the environment.")

    token = base64.b64encode(f"{key}:{secret}".encode()).decode()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base_url() + path, data=data, method=method)
    req.add_header("Authorization", f"Basic {token}")
    req.add_header("Accept", accept)
    req.add_header("Content-Type", "application/json")

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw, status = resp.read(), resp.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    except urllib.error.URLError as e:
        raise FivetranError(0, f"Could not reach Fivetran: {e.reason}")

    try:
        parsed = json.loads(raw) if raw else {}
    except ValueError:
        parsed = {"raw": raw.decode(errors="replace")}

    if status >= 400:
        raise FivetranError(status, explain(status, parsed, context), parsed)
    return parsed


def get_tables(connection_id: str) -> dict:
    """Return {(schema, table): table_config} for a connection.

    Reads data.schemas from GET /connections/{id}/schemas. The response shape was taken from
    Fivetran's docs examples; if it differs for your connector this returns an empty dict.
    """
    res = call("GET", f"/connections/{seg(connection_id)}/schemas")
    inner = res.get("data", res) if isinstance(res, dict) else {}
    out = {}
    for schema_name, schema in (inner.get("schemas") or {}).items():
        for table_name, table in (schema.get("tables") or {}).items():
            out[(schema_name, table_name)] = table
    return out


def find_case_hint(tables: dict, schema: str, table: str):
    """If the name exists with different capitalisation, return that (schema, table)."""
    for (s, t) in tables:
        if s.lower() == schema.lower() and t.lower() == table.lower():
            return (s, t)
    return None
