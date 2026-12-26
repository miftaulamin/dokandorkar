import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from ..config import settings
from ..deps import get_merchant_id
from ..schemas import UploadResult

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

ALLOWED_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}


@router.post("", response_model=UploadResult, status_code=201)
async def upload_image(
    file: UploadFile = File(...),
    merchant_id: int = Depends(get_merchant_id),
):
    ext = ALLOWED_TYPES.get((file.content_type or "").lower())
    if ext is None:
        raise HTTPException(
            status_code=415, detail="Only JPG, PNG, WebP, GIF or AVIF images are allowed"
        )
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=f"Image must be under {settings.max_upload_mb} MB")
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")

    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}{ext}"
    (settings.uploads_dir / filename).write_bytes(data)
    return UploadResult(url=f"/uploads/{filename}", bytes=len(data))
