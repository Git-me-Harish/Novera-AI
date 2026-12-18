"""
Document management API endpoints with RBAC.

FIXES:
  1. Document processing is queued in Redis Streams and executed by a
     separate worker. API worker restarts cannot silently lose ingestion jobs.

  2. /documents/{document_id}/status: the `status` query parameter shadowed
     Python's built-in and, more critically, shadowed FastAPI's `status`
     import used for HTTP codes. Renamed to `status_filter`.

  3. list_documents: the import `from app.db.session import AsyncSessionLocal`
     was duplicated (already imported at module level) and unused in the
     endpoint. Removed.

  4. The `status` import alias from fastapi is now only imported once and
     used consistently through the module.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional
from uuid import UUID

from fastapi import (
    APIRouter, Depends, File, HTTPException,
    Query, Request, UploadFile, status,
)
from loguru import logger
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.authorization import tenant_of
from app.api.dependencies.auth import get_current_admin_user
from app.core.principal import Principal
from app.db.session import get_db
from app.models.document import Chunk, Document, ChunkEditHistory
from app.models.user import User
from app.services.knowledge.access import base_in_organization, general_base
from app.services.tenancy import audit
from app.services.tenancy.audit import Action
from app.services.tenancy.quotas import QuotaExceeded, ensure_document_capacity
from app.services.document_processing.job_queue import document_job_queue
from app.services.document_processing.identity import stable_document_id
from app.utils.file_utils import FileValidator, file_handler

router = APIRouter()


# Response Models
class DocumentUploadResponse(BaseModel):
    document_id: str
    filename: str
    status: str
    message: str
    file_size_mb: float


class DocumentListItem(BaseModel):
    id: str
    knowledge_base_id: str
    filename: str
    doc_type: str
    department: Optional[str]
    total_pages: int
    total_chunks: int
    status: str
    upload_date: str
    processed_date: Optional[str]


class DocumentListResponse(BaseModel):
    total: int
    documents: List[DocumentListItem]


class MultiUploadResult(BaseModel):
    filename: str
    status: str
    message: str
    document_id: Optional[str] = None
    file_size_mb: Optional[float] = None
    error: Optional[str] = None


class MultiUploadResponse(BaseModel):
    total: int
    succeeded: int
    failed: int
    duplicates: int
    results: List[MultiUploadResult]


class ProcessingStatusResponse(BaseModel):
    document_id: str
    filename: str
    status: str
    total_pages: Optional[int]
    total_chunks: Optional[int]
    upload_date: Optional[str]
    processed_date: Optional[str]
    error: Optional[str]


async def _upload_base(db: AsyncSession, organization_id: UUID, base_id: Optional[UUID]) -> UUID:
    """The knowledge base an upload goes into: the one named, or General.

    A base of another organization is indistinguishable from a missing one.
    """
    if base_id is None:
        return (await general_base(db, organization_id)).id
    base = await base_in_organization(db, organization_id, base_id)
    if base is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")
    return base.id


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/documents/upload", response_model=DocumentUploadResponse)
async def upload_document(
    http_request: Request,
    file: UploadFile = File(...),
    doc_type: str = Query(...),
    department: Optional[str] = Query(None),
    knowledge_base_id: Optional[UUID] = Query(None, description="Defaults to the General base"),
    db: AsyncSession = Depends(get_db),
    current_user: Principal = Depends(get_current_admin_user),
):
    """Upload a document for processing. Admin only."""
    if not current_user.organization_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User must belong to an organization to upload documents",
        )
    base_id = await _upload_base(db, current_user.organization_id, knowledge_base_id)

    is_valid, error_message = FileValidator.validate_file(file)
    if not is_valid:
        raise HTTPException(status_code=400, detail=error_message)

    try:
        file_path, file_hash, file_size = await file_handler.save_upload_file(
            file, current_user.organization_id
        )
        
        document_id = stable_document_id(
            current_user.organization_id,
            file_hash,
        )

        existing_doc = (
            await db.execute(
                select(Document).where(
                    Document.file_hash == file_hash,
                    Document.organization_id == current_user.organization_id,
                )
            )
        ).scalar_one_or_none()

        if existing_doc:
            file_handler.delete_file(file_path)
            return DocumentUploadResponse(
                document_id=str(existing_doc.id),
                filename=existing_doc.filename,
                status="duplicate",
                message="This document already exists in your organization",
                file_size_mb=round(file_size / (1024 * 1024), 2),
            )

    except Exception as e:
        logger.error(f"Error during file upload: {e}")
        raise HTTPException(status_code=500, detail="Upload failed")

    # Document-count and storage quotas, checked under the organization row
    # lock and released by the commit that inserts the document.
    try:
        await ensure_document_capacity(db, current_user.organization_id, additional_bytes=file_size)
    except QuotaExceeded as exc:
        actor = audit.snapshot(current_user)
        await db.rollback()
        file_handler.delete_file(file_path)
        await audit.record_independent(Action.QUOTA_EXCEEDED, actor=actor, outcome="denied",
                                       details=exc.as_detail(), request=http_request)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.as_detail())

    try:
        file_path = file_handler.place(file_path, current_user.organization_id, document_id, file.filename)
        document = Document(
            id=document_id,
            filename=file.filename,
            original_filename=file.filename,
            file_path=str(file_path),
            file_size_bytes=file_size,
            file_hash=file_hash,
            doc_type=doc_type,
            department=department,
            status="pending",
            uploaded_by=current_user.id,
            organization_id=current_user.organization_id,
            knowledge_base_id=base_id,
            doc_metadata={
                "mime_type": FileValidator.get_mime_type(file.filename),
                "upload_source": "api",
                "uploaded_by_email": current_user.email,
                "organization_id": str(current_user.organization_id),
            },
        )
        db.add(document)
        audit.record(db, Action.DOCUMENT_UPLOADED, actor=current_user, target_type="document",
                     target_id=document_id,
                     details={"filename": file.filename, "bytes": file_size, "knowledge_base_id": str(base_id)},
                     request=http_request)
        await db.commit()
        await db.refresh(document)
        logger.info(f"Document record created: {document.id} for org {current_user.organization_id}")

    except Exception as e:
        logger.error(f"Database error: {e}")
        await db.rollback()
        file_handler.delete_file(file_path)
        raise HTTPException(status_code=500, detail="Could not save the document")

    try:
        await document_job_queue.enqueue(document.id, organization_id=document.organization_id)
    except Exception as e:
        logger.error(f"Document queue unavailable for {document.id}: {e}")
        document.status = "failed"
        document.processing_error = "Document processing queue unavailable"
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document processing is temporarily unavailable; please retry",
        )

    return DocumentUploadResponse(
        document_id=str(document.id),
        filename=document.filename,
        status="processing",
        message="Document uploaded successfully and queued for processing",
        file_size_mb=round(file_size / (1024 * 1024), 2),
    )


@router.post("/documents/upload-multiple", response_model=MultiUploadResponse)
async def upload_multiple_documents(
    http_request: Request,
    files: List[UploadFile] = File(...),
    doc_type: str = Query(...),
    department: Optional[str] = Query(None),
    knowledge_base_id: Optional[UUID] = Query(None, description="Defaults to the General base"),
    db: AsyncSession = Depends(get_db),
    current_user: Principal = Depends(get_current_admin_user),
):
    """Upload up to 20 documents in a single request. Admin only."""
    # Snapshot identity once: a rollback after one failed file expires the ORM
    # user, and reading it again on the next file would fail the whole batch.
    actor = audit.snapshot(current_user)
    if not actor.organization_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User must belong to an organization to upload documents",
        )

    if not files:
        raise HTTPException(status_code=400, detail="No files provided")
    if len(files) > 20:
        raise HTTPException(status_code=400, detail="Maximum 20 files per batch upload")
    base_id = await _upload_base(db, actor.organization_id, knowledge_base_id)
    # Settle the General base (created on first use) before per-file rollbacks.
    await db.commit()

    results: List[MultiUploadResult] = []
    succeeded = failed = duplicates = 0

    for file in files:
        file_path, saved = None, False
        try:
            is_valid, error_message = FileValidator.validate_file(file)
            if not is_valid:
                results.append(MultiUploadResult(
                    filename=file.filename or "unknown",
                    status="failed",
                    message=error_message,
                    error=error_message,
                ))
                failed += 1
                continue

            file_path, file_hash, file_size = await file_handler.save_upload_file(
                file, actor.organization_id
            )

            document_id = stable_document_id(
                actor.organization_id,
                file_hash,
            )

            existing_doc = (
                await db.execute(
                    select(Document).where(
                        Document.file_hash == file_hash,
                        Document.organization_id == actor.organization_id,
                    )
                )
            ).scalar_one_or_none()

            if existing_doc:
                file_handler.delete_file(file_path)
                results.append(MultiUploadResult(
                    filename=file.filename or "unknown",
                    status="duplicate",
                    message="This document already exists in your organization",
                    document_id=str(existing_doc.id),
                    file_size_mb=round(file_size / (1024 * 1024), 2),
                ))
                duplicates += 1
                continue

            try:
                await ensure_document_capacity(db, actor.organization_id, additional_bytes=file_size)
            except QuotaExceeded as exc:
                await db.rollback()
                file_handler.delete_file(file_path)
                await audit.record_independent(Action.QUOTA_EXCEEDED, actor=actor, outcome="denied",
                                               details=exc.as_detail(), request=http_request)
                results.append(MultiUploadResult(
                    filename=file.filename or "unknown",
                    status="failed",
                    message=str(exc),
                    file_size_mb=round(file_size / (1024 * 1024), 2),
                    error="quota_exceeded",
                ))
                failed += 1
                continue

            file_path = file_handler.place(file_path, actor.organization_id, document_id, file.filename)
            document = Document(
                id=document_id,
                filename=file.filename,
                original_filename=file.filename,
                file_path=str(file_path),
                file_size_bytes=file_size,
                file_hash=file_hash,
                doc_type=doc_type,
                department=department,
                status="pending",
                uploaded_by=actor.id,
                organization_id=actor.organization_id,
                knowledge_base_id=base_id,
                doc_metadata={
                    "mime_type": FileValidator.get_mime_type(file.filename),
                    "upload_source": "api_multi",
                    "uploaded_by_email": actor.email,
                    "organization_id": str(actor.organization_id),
                },
            )
            db.add(document)
            audit.record(db, Action.DOCUMENT_UPLOADED, actor=actor, target_type="document",
                         target_id=document_id,
                         details={"filename": file.filename, "bytes": file_size,
                                  "knowledge_base_id": str(base_id)},
                         request=http_request)
            await db.commit()
            saved = True
            await db.refresh(document)

            try:
                await document_job_queue.enqueue(document.id, organization_id=document.organization_id)
            except Exception as e:
                logger.error(f"Document queue unavailable for {document.id}: {e}")
                document.status = "failed"
                document.processing_error = "Document processing queue unavailable"
                await db.commit()
                results.append(MultiUploadResult(
                    filename=file.filename or "unknown",
                    status="failed",
                    message="Upload saved but could not be queued for processing",
                    document_id=str(document.id),
                    file_size_mb=round(file_size / (1024 * 1024), 2),
                    error="Processing queue unavailable",
                ))
                failed += 1
                continue

            results.append(MultiUploadResult(
                filename=file.filename or "unknown",
                status="processing",
                message="Queued for processing",
                document_id=str(document.id),
                file_size_mb=round(file_size / (1024 * 1024), 2),
            ))
            succeeded += 1

        except Exception as e:
            logger.error(f"Error processing file {file.filename}: {e}")
            # Release the session (and any quota lock) before the next file.
            await db.rollback()
            if file_path is not None and not saved:
                file_handler.delete_file(file_path)
            results.append(MultiUploadResult(
                filename=file.filename or "unknown",
                status="failed",
                message="Upload failed due to server error",
                error="server_error",
            ))
            failed += 1

    return MultiUploadResponse(
        total=len(files),
        succeeded=succeeded,
        failed=failed,
        duplicates=duplicates,
        results=results,
    )


@router.get("/documents", response_model=DocumentListResponse)
async def list_documents(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    doc_type: Optional[str] = Query(None),
    # FIX: renamed from `status` to `status_filter` to avoid shadowing the `status` import
    status_filter: Optional[str] = Query(None, alias="status"),
    department: Optional[str] = Query(None),
    knowledge_base_id: Optional[UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: Principal = Depends(get_current_admin_user),
):
    """
    List documents scoped to the current user's organization.
    """
    query = select(Document)

    query = query.where(Document.organization_id == tenant_of(current_user))

    if doc_type:
        query = query.where(Document.doc_type == doc_type)
    if status_filter:
        query = query.where(Document.status == status_filter)
    if department:
        query = query.where(Document.department == department)
    if knowledge_base_id:
        query = query.where(Document.knowledge_base_id == knowledge_base_id)

    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar()

    query = query.order_by(Document.upload_date.desc()).offset(skip).limit(limit)
    documents = (await db.execute(query)).scalars().all()

    logger.info(
        f"User {current_user.email} (org: {current_user.organization_id}) "
        f"retrieved {len(documents)} documents"
    )

    return DocumentListResponse(
        total=total,
        documents=[
            DocumentListItem(
                id=str(doc.id),
                knowledge_base_id=str(doc.knowledge_base_id),
                filename=doc.filename,
                doc_type=doc.doc_type,
                department=doc.department,
                total_pages=doc.total_pages or 0,
                total_chunks=doc.total_chunks or 0,
                status=doc.status,
                upload_date=doc.upload_date.isoformat(),
                processed_date=doc.processed_date.isoformat() if doc.processed_date else None,
            )
            for doc in documents
        ],
    )


@router.get("/documents/{document_id}/status", response_model=ProcessingStatusResponse)
async def get_document_status(
    document_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: Principal = Depends(get_current_admin_user),
):
    """Get processing status of a document — org-scoped."""
    query = select(Document).where(Document.id == document_id)

    query = query.where(Document.organization_id == tenant_of(current_user))

    document = (await db.execute(query)).scalar_one_or_none()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found or access denied")

    return ProcessingStatusResponse(
        document_id=str(document.id),
        filename=document.filename,
        status=document.status,
        total_pages=document.total_pages,
        total_chunks=document.total_chunks,
        upload_date=document.upload_date.isoformat() if document.upload_date else None,
        processed_date=document.processed_date.isoformat() if document.processed_date else None,
        error=document.processing_error,
    )


@router.delete("/documents/{document_id}")
async def delete_document(
    document_id: UUID,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: Principal = Depends(get_current_admin_user),
):
    """Delete a document and all its chunks. Admin only, org-scoped."""
    query = select(Document).where(Document.id == document_id)

    query = query.where(Document.organization_id == tenant_of(current_user))

    document = (await db.execute(query)).scalar_one_or_none()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found or access denied")

    file_path = Path(document.file_path)
    # Edit history holds chunk text and has no foreign key to cascade from.
    await db.execute(delete(ChunkEditHistory).where(ChunkEditHistory.document_id == document_id))
    await db.execute(delete(Chunk).where(Chunk.document_id == document_id))
    audit.record(db, Action.DOCUMENT_DELETED, actor=current_user, organization_id=document.organization_id,
                 target_type="document", target_id=document_id, details={"filename": document.filename},
                 request=http_request)
    await db.delete(document)
    await db.commit()
    # Only after the commit: a failed commit must not leave a row without its file.
    file_handler.delete_file(file_path)

    logger.info(
        f"Document deleted by {current_user.email} (org: {current_user.organization_id}): {document_id}"
    )
    return {"message": "Document deleted successfully", "document_id": str(document_id)}


@router.post("/documents/{document_id}/reprocess")
async def reprocess_document(
    document_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: Principal = Depends(get_current_admin_user),
):
    """Reprocess a document. Admin only, org-scoped."""
    query = select(Document).where(Document.id == document_id)

    query = query.where(Document.organization_id == tenant_of(current_user))

    document = (await db.execute(query)).scalar_one_or_none()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found or access denied")

    try:
        await document_job_queue.enqueue(
            document_id, organization_id=document.organization_id, operation="reprocess"
        )
    except Exception as e:
        logger.error(f"Document queue unavailable for reprocess {document_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document processing is temporarily unavailable; please retry",
        )

    logger.info(
        f"Reprocessing queued by {current_user.email} (org: {current_user.organization_id}): {document_id}"
    )
    return {"message": "Document reprocessing queued", "document_id": str(document_id)}


__all__ = ["router"]
