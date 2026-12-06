"""Bounded retrieval of claim-form PDFs linked from an official notice."""

import base64
import hashlib
import http.client
import re
import socket
import ssl
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup

from app.config import settings
from app.discovery import validate_source_url

MAX_HTML_BYTES = 1_000_000
MAX_PDF_BYTES = 3 * 1024 * 1024
MAX_DOCUMENT_PAGES = 3
FORM_TERMS = re.compile(r"claim[\s_-]+form|proof[\s_-]+of[\s_-]+claim|claim[\s_-]+application", re.I)
DOCUMENT_TERMS = re.compile(r"documents?|court\s+filings", re.I)


def fetch_document(url, allowed_hosts, limit):
    """Fetch a public HTTPS document with pinned DNS, a strict host list, and a byte cap."""
    parts, address = validate_source_url(url, allowed_hosts=allowed_hosts)
    connection = http.client.HTTPSConnection(parts.hostname, timeout=20, context=ssl.create_default_context())
    raw = socket.create_connection((address, 443), timeout=20)
    try:
        connection.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=parts.hostname)
        path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        connection.request(
            "GET",
            path,
            headers={
                "User-Agent": "SettlementClaimsAgent/0.1 (+official form retrieval)",
                "Accept": "text/html,application/pdf,application/octet-stream",
                "Accept-Encoding": "identity",
            },
        )
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"Official page returned HTTP {response.status}; redirects are not followed.")
        body = response.read(limit + 1)
        if len(body) > limit:
            raise ValueError("Official document exceeds the retrieval size limit.")
        return body, response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
    except http.client.HTTPException as exc:
        raise ValueError("The official server returned an invalid HTTP response.") from exc
    finally:
        connection.close()
        raw.close()


def _links(html, page_url, allowed_hosts):
    soup = BeautifulSoup(html, "html.parser")
    for anchor in soup.select("a[href]"):
        label = anchor.get_text(" ", strip=True)[:300]
        try:
            url = urljoin(page_url, anchor["href"]).split("#", 1)[0]
            parts = urlsplit(url)
            allowed = (
                parts.scheme == "https"
                and parts.hostname in allowed_hosts
                and parts.port in (None, 443)
                and parts.username is None
                and parts.password is None
            )
        except ValueError:
            continue
        if allowed:
            yield {"title": label or parts.path.rsplit("/", 1)[-1] or "Official document", "url": url}


def _is_pdf_link(url):
    parts = urlsplit(url)
    if parts.path.lower().endswith(".pdf"):
        return True
    # Some administrators serve PDFs through a document handler.
    if parts.path.rstrip("/").rsplit("/", 1)[-1].lower() == "documenthandler":
        document = parse_qs(parts.query).get("docPath", [])
        return len(document) == 1 and document[0].lower().endswith(".pdf")
    return False


def find_form_candidates(notice_url):
    """Find potential forms on the notice and at most two Documents links."""
    configured_hosts = settings.source_allowed_hosts
    allowed_hosts = {host.strip().lower() for host in configured_hosts.split(",") if host.strip()}
    body, content_type = fetch_document(notice_url, configured_hosts, MAX_HTML_BYTES)
    if body.startswith(b"%PDF-"):
        return [{"title": "Official notice PDF", "url": notice_url, "kind": "pdf"}]
    html_types = {"text/html", "application/xhtml+xml", ""}
    if content_type not in html_types:
        raise ValueError("The official notice is not an HTML page or PDF.")

    links = list(_links(body, notice_url, allowed_hosts))
    document_urls = dict.fromkeys(
        item["url"]
        for item in links
        if item["url"] != notice_url
        and not _is_pdf_link(item["url"])
        and DOCUMENT_TERMS.search(item["title"] + " " + item["url"])
    )
    for url in list(document_urls)[: MAX_DOCUMENT_PAGES - 1]:
        try:
            document, document_type = fetch_document(url, configured_hosts, MAX_HTML_BYTES)
        except (ValueError, OSError):
            continue
        if document_type in html_types and not document.startswith(b"%PDF-"):
            links.extend(_links(document, url, allowed_hosts))

    candidates = {}
    for item in links:
        url = item["url"]
        if FORM_TERMS.search(item["title"] + " " + url):
            kind = "pdf" if _is_pdf_link(url) else "website"
            candidates.setdefault(url, {**item, "kind": kind})
        if len(candidates) == 50:
            break
    return list(candidates.values())


def retrieve_form_pdf(notice_url, selected_url):
    """Re-discover the selected official PDF before returning its bounded in-memory bytes."""
    allowed_hosts = settings.source_allowed_hosts
    candidates = find_form_candidates(notice_url)
    match = next((item for item in candidates if item["url"] == selected_url and item["kind"] == "pdf"), None)
    if not match:
        raise ValueError("Choose a PDF claim form found on the current official notice page.")
    data, content_type = fetch_document(selected_url, allowed_hosts, MAX_PDF_BYTES)
    if not data.startswith(b"%PDF-") or content_type not in {
        "application/pdf",
        "application/octet-stream",
        "",
    }:
        raise ValueError("The selected official link did not return a PDF.")
    return {
        "title": match["title"],
        "url": selected_url,
        "pdf_base64": base64.b64encode(data).decode("ascii"),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
