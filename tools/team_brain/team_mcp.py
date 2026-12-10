"""Use the same OAuth handoff and MCP surface as the publishing client."""

import hashlib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import time
import uuid
from pathlib import Path
from urllib import error, parse, request


class BrainError(RuntimeError):
    pass


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise BrainError("Unexpected redirect from the configured loopback endpoint")


def retry_delay(headers):
    value = headers.get("Retry-After", "60").strip()
    if value.isdecimal():
        return max(1, int(value))
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is not None:
            return max(1, int((date - datetime.now(timezone.utc)).total_seconds()) + 1)
    except (TypeError, ValueError, OverflowError):
        pass
    return 60


def post(url, payload, headers):
    client = request.build_opener(request.ProxyHandler({}), NoRedirect())
    req = request.Request(url, data=payload, headers=headers)
    try:
        for attempt in range(5):
            try:
                stream = client.open(req, timeout=45)
                break
            except error.HTTPError as exc:
                if exc.code != 429:
                    raise
                delay = retry_delay(exc.headers)
                exc.close()
                if attempt == 4 or delay > 120:
                    raise BrainError(f"Team endpoint request failed (HTTPError, status 429); retry after {delay}s") from None
                time.sleep(delay)
        with stream as response:
            data = response.read().decode()
            if response.headers.get_content_type() == "text/event-stream":
                data = next(line[6:] for line in data.splitlines() if line.startswith("data: "))
            return json.loads(data)
    except (error.URLError, ValueError, StopIteration) as exc:
        raise BrainError(f"Team endpoint request failed ({type(exc).__name__}, "
                         f"status {getattr(exc, 'code', 'unknown')})") from None


class TeamClient:
    def __init__(self, endpoint, credentials):
        if credentials["mcp_url"] != endpoint:
            raise BrainError("Credential endpoint differs from configured target")
        self.endpoint = endpoint
        form = parse.urlencode({"grant_type": "client_credentials",
                                "client_id": credentials["client_id"],
                                "client_secret": credentials["client_secret"]})
        token = post(endpoint.removesuffix("/mcp") + "/token", form.encode(),
                     {"Content-Type": "application/x-www-form-urlencoded"})
        self.headers = {"Authorization": "Bearer " + token["access_token"],
                        "Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream"}

    def call(self, name, **arguments):
        rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": name, "arguments": arguments}}
        reply = post(self.endpoint, json.dumps(rpc).encode(), self.headers)
        result = reply.get("result", {})
        if "error" in reply or result.get("isError") or not result.get("content"):
            message = (result.get("content") or [{}])[0].get("text", "")
            try:
                code = json.loads(message).get("code", "rejected")
            except ValueError:
                code = "rejected"
            raise BrainError(f"MCP {name} failed ({code})")
        return json.loads(result["content"][0]["text"])

    def check_identity(self, brain_id, source, client_id):
        who = self.call("whoami")
        catalog = self.call("list_skills", schema_version=2, limit=1)
        if (who.get("transport") != "oauth" or who.get("client_id") != client_id
                or who.get("source_id") != source or who.get("profile") != "memory-writer"
                or not {"read", "write"}.issubset(who.get("scopes", []))
                or catalog.get("brain_id") != brain_id):
            raise BrainError("Team identity, source, writer profile or GBrain instance mismatch")


def check_page(page, proof):
    body = page.get("compiled_truth", "").strip()
    if (page.get("slug") != proof["slug"] or page.get("source_id") != proof["source"]
            or hashlib.sha256(body.encode()).hexdigest() != proof["body_sha256"]):
        raise BrainError("Page source, slug or complete body digest differs")


def connect_team(endpoint, handoff, brain_id, source):
    credentials = json.loads(Path(handoff).read_text())
    client = TeamClient(endpoint, credentials)
    client.check_identity(brain_id, source, credentials["client_id"])
    return client

def verify_page(endpoint, handoff, brain_id, source, previous=None):
    writer = connect_team(endpoint, handoff, brain_id, source)
    if previous:
        check_page(writer.call("get_page", slug=previous["slug"], source_id=source), previous)
    marker = str(uuid.uuid4())
    slug = "notes/catforge-brain-check-" + marker
    body = f"# CatForge team brain verification\n\nInstance {brain_id}\n\nMarker {marker}"
    proof = {"brain_id": brain_id, "source": source, "slug": slug, "marker": marker,
             "body_sha256": hashlib.sha256(body.encode()).hexdigest()}
    writer.call("put_page", slug=slug, content="---\ntype: note\n---\n\n" + body,
                request_id=marker)
    reader = connect_team(endpoint, handoff, brain_id, source)
    page = reader.call("get_page", slug=slug, source_id=source)
    check_page(page, proof)
    return {**proof, "revision": page.get("revision"), "profile": "memory-writer",
            "previous_page_verified": previous["slug"] if previous else None}
