"""File upload endpoints backed by MongoDB GridFS with legacy object-store reads.

Attachments belong to an order or an enquiry. DB (`files` collection) is source of
truth; storage holds the bytes. Soft-delete on remove (storage has no delete API).
"""
import os
import uuid
import mimetypes
import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import requests
from bson import ObjectId
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Form, Query
from fastapi.responses import Response

from database import get_db
from security import get_current_user, audit_log

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/files", tags=["files"])

_gridfs_bucket_cache = None


def _gridfs_bucket():
    global _gridfs_bucket_cache
    if _gridfs_bucket_cache is None:
        from gridfs import GridFSBucket
        from database import get_client
        _gridfs_bucket_cache = GridFSBucket(get_client().delegate[os.environ["DB_NAME"]])
    return _gridfs_bucket_cache


def _put(path: str, data: bytes, content_type: str) -> dict:
    """Store new uploads in the application's existing MongoDB via GridFS."""
    bucket = _gridfs_bucket()
    file_id = bucket.upload_from_stream(
        Path(path).name,
        data,
        metadata={"contentType": content_type, "legacyPath": path},
    )
    return {"path": str(file_id), "size": len(data)}


def _get(path: str) -> tuple[bytes, str]:
    """Read GridFS files; retain legacy object-store reads for older attachments."""
    try:
        file_id = ObjectId(path)
    except Exception:
        file_id = None
    if file_id is not None:
        from gridfs.errors import NoFile
        try:
            stream = _gridfs_bucket().open_download_stream(file_id)
            return stream.read(), (stream.metadata or {}).get("contentType", "application/octet-stream")
        except NoFile:
            raise HTTPException(status_code=404, detail="File missing")

    # Older records reference the retired external object-store path.
    import requests
    base = (os.environ.get("INTEGRATION_PROXY_URL") or "").strip() or "https://integrations.emergentagent.com"
    storage_url = base.rstrip("/") + "/objstore/api/v1/storage"
    emergent_key = os.environ.get("EMERGENT_LLM_KEY", "").strip()
    if not emergent_key:
        raise HTTPException(status_code=503, detail="This older attachment uses unavailable legacy storage.")
    init = requests.post(f"{storage_url}/init", json={"emergent_key": emergent_key}, timeout=30)
    init.raise_for_status()
    storage_key = init.json().get("storage_key")
    if not storage_key:
        raise HTTPException(status_code=503, detail="Legacy attachment storage is unavailable.")
    response = requests.get(
        f"{storage_url}/objects/{path}",
        headers={"X-Storage-Key": storage_key},
        timeout=60,
    )
    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="File missing")
    response.raise_for_status()
    return response.content, response.headers.get("Content-Type", "application/octet-stream")


ALLOWED_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif",
               ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt", ".zip"}
ALLOWED_MIME_PREFIXES = ("image/", "application/pdf", "application/msword",
                         "application/vnd.openxmlformats-officedocument",
                         "application/vnd.ms-excel", "text/plain", "text/csv",
                         "application/zip", "application/x-zip-compressed",
                         "application/octet-stream")


def _safe_ext(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    return ext if ext in ALLOWED_EXT else ""


async def _load_parent(db, parent_type: str, parent_id: str) -> dict:
    if parent_type not in ("order", "enquiry"):
        raise HTTPException(status_code=400, detail="parent_type must be 'order' or 'enquiry'")
    coll = db.orders if parent_type == "order" else db.enquiries
    try:
        doc = await coll.find_one({"_id": ObjectId(parent_id)})
    except Exception:
        raise HTTPException(status_code=404, detail="Parent not found")
    if not doc:
        raise HTTPException(status_code=404, detail="Parent not found")
    return doc


def _can_access(user: dict, parent: dict) -> bool:
    if user["role"] == "admin":
        return True
    return parent.get("customer_id") == user["id"]


@router.post("/upload")
async def upload_file(
    parent_type: Literal["order", "enquiry"] = Form(...),
    parent_id: str = Form(...),
    note: str = Form(""),
    file: UploadFile = File(...),
    user=Depends(get_current_user),
):
    db = get_db()
    parent = await _load_parent(db, parent_type, parent_id)
    if not _can_access(user, parent):
        raise HTTPException(status_code=403, detail="Forbidden")

    ext = _safe_ext(file.filename or "")
    if not ext:
        raise HTTPException(status_code=400, detail="File type not allowed")

    max_mb = int(os.environ.get("MAX_UPLOAD_MB", "10"))
    contents = await file.read()
    if len(contents) > max_mb * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"File too large (max {max_mb}MB)")
    if not contents:
        raise HTTPException(status_code=400, detail="Empty file")

    mime = file.content_type or mimetypes.guess_type(file.filename or "")[0] or "application/octet-stream"
    if not any(mime.startswith(p) for p in ALLOWED_MIME_PREFIXES):
        raise HTTPException(status_code=400, detail=f"MIME type not allowed: {mime}")

    storage_path = f"{APP_NAME}/uploads/{user['id']}/{uuid.uuid4().hex}{ext}"
    try:
        result = await asyncio.to_thread(_put, storage_path, contents, mime)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Upload failed: {e}")
        raise HTTPException(status_code=502, detail="Upload failed")

    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "parent_type": parent_type,
        "parent_id": parent_id,
        "owner_id": user["id"],
        "owner_email": user["email"],
        "original_name": (file.filename or "file")[:200],
        "storage_path": result.get("path") or storage_path,
        "storage_backend": "mongodb_gridfs",
        "size": result.get("size", len(contents)),
        "mime": mime,
        "note": (note or "")[:500],
        "is_deleted": False,
        "created_at": now,
    }
    res = await db.files.insert_one(doc)
    await audit_log("file_uploaded", user["id"], user["email"], parent_type, parent_id,
                    {"file_id": str(res.inserted_id), "name": doc["original_name"], "size": doc["size"]})
    return {
        "id": str(res.inserted_id),
        "original_name": doc["original_name"],
        "size": doc["size"],
        "mime": doc["mime"],
        "note": doc["note"],
        "created_at": doc["created_at"],
        "owner_email": doc["owner_email"],
    }


@router.get("/list")
async def list_files(parent_type: str = Query(...), parent_id: str = Query(...),
                     user=Depends(get_current_user)):
    db = get_db()
    parent = await _load_parent(db, parent_type, parent_id)
    if not _can_access(user, parent):
        raise HTTPException(status_code=403, detail="Forbidden")
    items = await db.files.find(
        {"parent_type": parent_type, "parent_id": parent_id, "is_deleted": {"$ne": True}}
    ).sort("created_at", -1).to_list(200)
    return [{
        "id": str(f["_id"]),
        "original_name": f["original_name"],
        "size": f["size"],
        "mime": f.get("mime"),
        "note": f.get("note", ""),
        "created_at": f.get("created_at"),
        "owner_email": f.get("owner_email"),
    } for f in items]


@router.get("/{fid}/download")
async def download_file(fid: str, user=Depends(get_current_user)):
    db = get_db()
    try:
        f = await db.files.find_one({"_id": ObjectId(fid), "is_deleted": {"$ne": True}})
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not f:
        raise HTTPException(status_code=404, detail="Not found")
    parent = await _load_parent(db, f["parent_type"], f["parent_id"])
    if not _can_access(user, parent):
        raise HTTPException(status_code=403, detail="Forbidden")
    try:
        content, ctype = await asyncio.to_thread(_get, f["storage_path"])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Download failed: {e}")
        raise HTTPException(status_code=502, detail="Download failed")
    filename = f["original_name"].replace('"', "'")
    return Response(
        content=content,
        media_type=f.get("mime") or ctype,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.delete("/{fid}")
async def delete_file(fid: str, user=Depends(get_current_user)):
    db = get_db()
    try:
        f = await db.files.find_one({"_id": ObjectId(fid)})
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not f:
        raise HTTPException(status_code=404, detail="Not found")
    linked_proof = await get_db().payments.find_one({"proof_file_id": fid})
    if linked_proof:
        raise HTTPException(status_code=409, detail="Payment evidence is retained as part of the financial record")
    if user["role"] != "admin" and f.get("owner_id") != user["id"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    await db.files.update_one({"_id": f["_id"]}, {"$set": {"is_deleted": True}})
    await audit_log("file_deleted", user["id"], user["email"], f["parent_type"], f["parent_id"],
                    {"file_id": fid, "name": f["original_name"]})
    return {"success": True}
