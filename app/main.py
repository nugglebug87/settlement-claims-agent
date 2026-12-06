import hmac
from datetime import datetime
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app import services
from app.pdf_forms import fill_pdf, inspect_pdf, render_pdf_pages
from app.pdf_downloads import remember_pdf, retrieve_pdf
from app.official_forms import find_form_candidates, retrieve_form_pdf
from app.source_catalog import CATALOG
from app.engine import record_classification
from app.models import DiscoveryObservation
from app.schemas import DuplicateReviewInput
from app.auth import authenticate, create_session, rate_limit_login, signature
from app.config import settings
from app.db import get_db
from app.discovery import run_source, validate_source_url
from app.engine import aware, case_key, evaluate, fingerprint, priority, quality_flags
from app.models import Audit, Claim, Evidence, Notification, Opportunity, Profile, Source, SourceRun
from app.monitor import monitor, redis_client, start_worker
from app.schemas import (
    ApprovalInput,
    ConfirmationInput,
    EvidenceInput,
    LoginInput,
    OpportunityInput,
    ProfileInput,
    SourceInput,
    StatusInput,
    VerifyInput,
    FormFieldsInput,
    PdfUpload,
    OfficialFormSelection,
)

STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app):
    settings.validate_production()
    stop = start_worker() if settings.worker_enabled else None
    yield
    if stop:
        stop.set()


app = FastAPI(
    title="Settlement Claims Agent",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, exc: RequestValidationError):
    details = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
    return JSONResponse({"detail": details}, status_code=422)


@app.middleware("http")
async def security_headers(request, call_next):
    if request.method in {"POST", "PUT", "PATCH"}:
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            pdf_request = request.url.path == "/api/pdf/inspect" or (
                request.url.path.startswith("/api/claims/") and request.url.path.endswith("/pdf")
            )
            limit = 4300000 if pdf_request else 150000
            if len(body) > limit:
                return JSONResponse({"detail": "Request exceeds the upload limit."}, status_code=413)
        request._body = bytes(body)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


@app.exception_handler(IntegrityError)
async def integrity_error(request, exc):
    return JSONResponse(
        {"detail": "This record already exists or changed concurrently. Refresh and retry."}, status_code=409
    )


def record(row):
    values = {column.name: getattr(row, column.name) for column in row.__table__.columns}
    return jsonable_encoder(
        {key: aware(value) if isinstance(value, datetime) else value for key, value in values.items()}
    )


def get_record(db, model, id, lock=False):
    query = select(model).where(model.id == id)
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, "Record not found.")
    return row


def profile(db, lock=False):
    query = select(Profile).where(Profile.id == "owner")
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        row = Profile(id="owner", name="My profile", facts={})
        db.add(row)
        db.flush()
    return row


def claim_context(db, id):
    person = profile(db, True)
    claim = get_record(db, Claim, id, True)
    opportunity = get_record(db, Opportunity, claim.opportunity_id, True)
    return claim, person, opportunity


@app.get("/health")
def health(db=Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        # Confirm migration exists, not only that the database accepts connections.
        db.execute(text("SELECT version_num FROM alembic_version"))
        client = redis_client()
        if client:
            client.ping()
        return {"status": "ok", "database": "ok", "redis": "ok" if client else "not_configured"}
    except Exception:
        return JSONResponse({"status": "unavailable"}, status_code=503)


@app.post("/api/login")
def login(data: LoginInput, request: Request, response: Response):
    if request.headers.get("origin") != settings.app_url.rstrip("/"):
        raise HTTPException(403, "Invalid request origin.")
    rate_limit_login(request)
    if not settings.app_password or not hmac.compare_digest(
        data.password.encode(), settings.app_password.encode()
    ):
        raise HTTPException(401, "Invalid password or APP_PASSWORD is not configured.")
    token, csrf = create_session()
    response.set_cookie(
        "claims_session",
        token,
        httponly=True,
        secure=settings.app_env == "production",
        samesite="strict",
        max_age=43200,
    )
    return {"csrf_token": csrf}


@app.get("/api/session", dependencies=[Depends(authenticate)])
def session(request: Request):
    return {"csrf_token": signature("csrf:" + request.cookies["claims_session"])}


@app.post("/api/logout", dependencies=[Depends(authenticate)])
def logout(response: Response):
    response.delete_cookie("claims_session")
    return {"ok": True}


@app.get("/api/profile", dependencies=[Depends(authenticate)])
def read_profile(db=Depends(get_db)):
    row = profile(db)
    db.commit()
    return record(row)


@app.put("/api/profile", dependencies=[Depends(authenticate)])
def save_profile(data: ProfileInput, db=Depends(get_db)):
    row = profile(db, True)
    row.name, row.facts, row.revision = data.name, data.facts, row.revision + 1
    services.audit(db, "profile.updated", row.id, {"revision": row.revision, "fields": sorted(data.facts)})
    db.commit()
    return record(row)


def enriched(opportunity, person):
    eligibility = evaluate(opportunity.rules, person.facts)
    return {
        **record(opportunity),
        "classification": record_classification(opportunity),
        "eligibility": eligibility,
        "priority": priority(
            eligibility["status"],
            opportunity.deadline,
            opportunity.expected_payout,
            opportunity.category,
            opportunity.proof_required,
            opportunity.verified and record_classification(opportunity) == "open_claim",
        ),
    }


@app.get("/api/dashboard", dependencies=[Depends(authenticate)])
def dashboard(db=Depends(get_db)):
    person = profile(db)
    opportunities = [
        enriched(o, person) for o in db.scalars(select(Opportunity).order_by(Opportunity.created_at.desc()))
    ]
    claims = [record(c) for c in db.scalars(select(Claim).order_by(Claim.updated_at.desc()))]
    db.commit()
    return {
        "opportunities": sorted(opportunities, key=lambda o: o["priority"]["score"], reverse=True),
        "claims": claims,
        "notifications": [
            record(n)
            for n in db.scalars(select(Notification).order_by(Notification.created_at.desc()).limit(100))
        ],
        "configuration": {
            "database": "postgresql" if "postgres" in settings.database_url else "sqlite (development)",
            "redis": bool(settings.redis_url),
            "ai_discovery": bool(settings.openai_api_key),
            "worker_enabled": settings.worker_enabled,
        },
    }


@app.post("/api/opportunities", dependencies=[Depends(authenticate)])
def add_opportunity(data: OpportunityInput, db=Depends(get_db)):
    opportunity, duplicate = services.ingest(db, data)
    db.commit()
    return {"opportunity": record(opportunity), "duplicate": duplicate}


@app.put("/api/opportunities/{id}", dependencies=[Depends(authenticate)])
def edit_opportunity(id: str, data: OpportunityInput, db=Depends(get_db)):
    row = get_record(db, Opportunity, id, True)
    # A discovered article can be replaced with its verified official form before handoff.
    if fingerprint(data.official_url) != row.fingerprint:
        if db.scalar(
            select(Claim).where(
                Claim.opportunity_id == id, Claim.status.notin_(["prepared", "approved_for_handoff"])
            )
        ):
            raise HTTPException(409, "Claim URL cannot change after human handoff.")
        row.fingerprint = fingerprint(data.official_url)
    for key, value in data.model_dump(exclude={"source_excerpt"}).items():
        setattr(row, key, value)
    row.case_key = case_key(data.case_number)
    row.provenance = {**row.provenance, "excerpt": data.source_excerpt}
    row.quality_flags = quality_flags(data.official_url, data.source_excerpt + " " + data.summary)
    row.verified, row.verification_notes, row.revision = False, None, row.revision + 1
    services.audit(db, "opportunity.updated", id, {"revision": row.revision})
    db.commit()
    return record(row)


@app.get("/api/opportunities/{id}/observations", dependencies=[Depends(authenticate)])
def observations(id: str, db=Depends(get_db)):
    get_record(db, Opportunity, id)
    return [
        record(o)
        for o in db.scalars(
            select(DiscoveryObservation)
            .where(DiscoveryObservation.opportunity_id == id)
            .order_by(DiscoveryObservation.created_at.desc())
            .limit(100)
        )
    ]


@app.post("/api/opportunities/{id}/duplicate-review", dependencies=[Depends(authenticate)])
def review_duplicate(id: str, data: DuplicateReviewInput, db=Depends(get_db)):
    row = get_record(db, Opportunity, id, True)
    row.duplicate_review_notes = data.notes
    row.verified = False
    row.revision += 1
    services.audit(db, "opportunity.duplicate_reviewed", id, data.model_dump())
    db.commit()
    return record(row)


@app.post("/api/opportunities/{id}/verify", dependencies=[Depends(authenticate)])
def verify_opportunity(id: str, data: VerifyInput, db=Depends(get_db)):
    row = get_record(db, Opportunity, id, True)
    services.verify(db, row, data)
    db.commit()
    return record(row)


@app.post("/api/opportunities/{id}/prepare", dependencies=[Depends(authenticate)])
def prepare_claim(id: str, db=Depends(get_db)):
    person = profile(db, True)
    opportunity = get_record(db, Opportunity, id, True)
    claim = services.prepare(db, person, opportunity)
    db.commit()
    return record(claim)


@app.put("/api/opportunities/{id}/form-fields", dependencies=[Depends(authenticate)])
def save_form_fields(id: str, data: FormFieldsInput, db=Depends(get_db)):
    person = profile(db, True)
    row = get_record(db, Opportunity, id, True)
    existing = db.scalar(select(Claim).where(Claim.opportunity_id == id))
    if existing and existing.status not in {"prepared", "approved_for_handoff"}:
        raise HTTPException(409, "Form fields cannot change after submission handoff.")
    services.ready(person, row)
    row.provenance = {
        **row.provenance,
        "form_fields": [f.model_dump() for f in data.fields],
        "pdf_sha256": data.pdf_sha256,
    }
    row.revision += 1
    services.audit(db, "form.fields_reviewed", id, {"field_count": len(data.fields)})
    db.commit()
    return record(row)


@app.get("/api/opportunities/{id}/form-candidates", dependencies=[Depends(authenticate)])
def official_form_candidates(id: str, db=Depends(get_db)):
    opportunity = get_record(db, Opportunity, id)
    if not opportunity.official_notice_url:
        raise HTTPException(409, "Add the official settlement notice URL before looking for its claim form.")
    try:
        return {"candidates": find_form_candidates(opportunity.official_notice_url)}
    except (ValueError, OSError) as exc:
        raise HTTPException(422, f"Could not search the official notice: {exc}") from exc


@app.post("/api/opportunities/{id}/official-form", dependencies=[Depends(authenticate)])
def official_form_pdf(id: str, data: OfficialFormSelection, db=Depends(get_db)):
    opportunity = get_record(db, Opportunity, id)
    if not opportunity.official_notice_url:
        raise HTTPException(409, "Add the official settlement notice URL before retrieving its claim form.")
    try:
        return retrieve_form_pdf(opportunity.official_notice_url, data.url)
    except (ValueError, OSError) as exc:
        raise HTTPException(422, f"Could not retrieve that official form: {exc}") from exc


@app.post("/api/opportunities/{id}/evidence", dependencies=[Depends(authenticate)])
def record_evidence(id: str, data: EvidenceInput, db=Depends(get_db)):
    person = profile(db, True)
    get_record(db, Opportunity, id, True)
    row = Evidence(
        profile_id=person.id, opportunity_id=id, reference=data.reference, description=data.description
    )
    db.add(row)
    person.revision += 1
    db.flush()
    services.audit(db, "evidence.recorded", row.id, {"opportunity_id": id, "personally_verified": True})
    db.commit()
    return record(row)


@app.post("/api/claims/{id}/approve", dependencies=[Depends(authenticate)])
def approve_claim(id: str, data: ApprovalInput, db=Depends(get_db)):
    claim, person, opportunity = claim_context(db, id)
    services.approve(db, claim, person, opportunity, data)
    db.commit()
    return record(claim)


@app.post("/api/claims/{id}/handoff", dependencies=[Depends(authenticate)])
def handoff_claim(id: str, db=Depends(get_db)):
    claim, person, opportunity = claim_context(db, id)
    result = services.handoff(db, claim, person, opportunity)
    db.commit()
    return result


@app.post("/api/claims/{id}/confirmation", dependencies=[Depends(authenticate)])
def confirm_claim(id: str, data: ConfirmationInput, db=Depends(get_db)):
    claim = get_record(db, Claim, id, True)
    services.confirm(db, claim, data)
    db.commit()
    return record(claim)


@app.post("/api/claims/{id}/status", dependencies=[Depends(authenticate)])
def status_claim(id: str, data: StatusInput, db=Depends(get_db)):
    claim = get_record(db, Claim, id, True)
    services.update_status(db, claim, data)
    db.commit()
    return record(claim)


@app.get("/api/claims/{id}/packet", dependencies=[Depends(authenticate)])
def export_packet(id: str, db=Depends(get_db)):
    claim = get_record(db, Claim, id)
    return JSONResponse(
        claim.packet, headers={"Content-Disposition": f'attachment; filename="claim-{claim.id}.json"'}
    )


@app.post("/api/pdf/inspect", dependencies=[Depends(authenticate)])
def inspect_uploaded_pdf(data: PdfUpload):
    # Files are processed in memory. Only reviewed destinations and a digest are saved.
    return inspect_pdf(data.pdf_base64)


@app.get("/api/claims/{id}/browser-packet", dependencies=[Depends(authenticate)])
def browser_packet(id: str, db=Depends(get_db)):
    from urllib.parse import urlsplit

    claim, person, opportunity = claim_context(db, id)
    services.current_packet(claim, person, opportunity)
    if claim.status not in {"prepared", "approved_for_handoff", "awaiting_human"}:
        raise HTTPException(409, "Browser filling is available before confirmed submission only.")
    destination = urlsplit(claim.packet["official_url"])
    if destination.scheme != "https" or destination.username or destination.password:
        raise HTTPException(409, "Browser filling requires a verified HTTPS official form URL.")
    return {
        "claim_id": claim.id,
        "title": claim.packet["title"],
        "packet_hash": claim.packet_hash,
        "official_url": claim.packet["official_url"],
        "fields": [
            {"label": f["label"], "kind": f["kind"], "value": f["value"]}
            for f in claim.packet.get("form_fields", [])
            if f["kind"] in {"text", "number"} and f.get("value") is not None
        ],
    }


@app.get("/api/browser-extension", dependencies=[Depends(authenticate)])
def download_browser_extension():
    import io
    import zipfile

    source = Path(__file__).resolve().parents[1] / "extension"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in ("manifest.json", "page.js", "popup.js", "popup.html", "popup.css", "README.md"):
            archive.write(source / name, name)
    return Response(
        output.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="settlement-claim-form-helper.zip"'},
    )


@app.post("/api/claims/{id}/pdf", dependencies=[Depends(authenticate)])
def export_pdf(id: str, data: PdfUpload, request: Request, db=Depends(get_db), preview: bool = False):
    claim = get_record(db, Claim, id)
    person = profile(db)
    opportunity = get_record(db, Opportunity, claim.opportunity_id)
    services.current_packet(claim, person, opportunity)
    if claim.status not in {"prepared", "approved_for_handoff"}:
        raise HTTPException(409, "PDF drafts are available before submission handoff only.")
    draft = fill_pdf(data.pdf_base64, claim.packet)
    pages = render_pdf_pages(draft) if preview else None
    url = remember_pdf(
        draft,
        request.cookies["claims_session"],
        f"claim-{claim.id}-unsigned-draft.pdf",
    )
    result = {"download_url": url, "expires_in_seconds": 120}
    if pages is not None:
        result["pages"] = pages
    return result


@app.get("/api/pdf/drafts/{token}", dependencies=[Depends(authenticate)])
def download_pdf(token: str, request: Request):
    data, filename = retrieve_pdf(token, request.cookies["claims_session"])
    return Response(
        data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/sources", dependencies=[Depends(authenticate)])
def sources(db=Depends(get_db)):
    return {
        "sources": [record(s) for s in db.scalars(select(Source).order_by(Source.created_at.desc()))],
        "runs": [
            record(r) for r in db.scalars(select(SourceRun).order_by(SourceRun.created_at.desc()).limit(50))
        ],
    }


@app.post("/api/sources", dependencies=[Depends(authenticate)])
def add_source(data: SourceInput, db=Depends(get_db)):
    try:
        validate_source_url(data.url)
    except (ValueError, OSError):
        raise HTTPException(
            422, "Source must be a public HTTPS URL on the configured SOURCE_ALLOWED_HOSTS allowlist."
        )
    row = Source(**data.model_dump())
    db.add(row)
    db.flush()
    services.audit(db, "source.created", row.id)
    db.commit()
    return record(row)


@app.post("/api/source-catalog", dependencies=[Depends(authenticate)])
def import_catalog(db=Depends(get_db)):
    existing = set(db.scalars(select(Source.url)))
    count = 0
    for name, url, stream, role in CATALOG:
        if url not in existing:
            db.add(
                Source(name=name, url=url, stream=stream, source_role=role, kind="html_links", enabled=False)
            )
            existing.add(url)
            count += 1
    services.audit(db, "sources.catalog_imported", "owner", {"added": count})
    db.commit()
    return {"added": count}


@app.post("/api/sources/{id}/toggle", dependencies=[Depends(authenticate)])
def toggle_source(id: str, db=Depends(get_db)):
    row = get_record(db, Source, id, True)
    row.enabled = not row.enabled
    services.audit(db, "source.toggled", id, {"enabled": row.enabled})
    db.commit()
    return record(row)


@app.post("/api/sources/{id}/run", dependencies=[Depends(authenticate)])
def discover_source(id: str, db=Depends(get_db)):
    row = get_record(db, Source, id, True)
    run = run_source(db, row)
    db.commit()
    return record(run)


@app.post("/api/monitor", dependencies=[Depends(authenticate)])
def run_monitor(db=Depends(get_db)):
    profile(db, True)
    monitor(db)
    services.audit(db, "monitor.requested", "owner")
    db.commit()
    return {"ok": True}


@app.post("/api/notifications/{id}/read", dependencies=[Depends(authenticate)])
def mark_read(id: str, db=Depends(get_db)):
    get_record(db, Notification, id, True).read = True
    db.commit()
    return {"ok": True}


@app.get("/api/audit", dependencies=[Depends(authenticate)])
def read_audit(offset: int = 0, db=Depends(get_db)):
    if offset < 0:
        raise HTTPException(422, "Offset must be nonnegative.")
    return [
        record(a)
        for a in db.scalars(select(Audit).order_by(Audit.created_at.desc()).offset(offset).limit(100))
    ]


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse(
        STATIC / "sw.js", media_type="application/javascript", headers={"Cache-Control": "no-cache"}
    )


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


if STATIC.exists():
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
