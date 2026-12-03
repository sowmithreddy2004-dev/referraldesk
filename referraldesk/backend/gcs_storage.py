import os
import shutil

BUCKET = os.environ.get("UPLOAD_BUCKET")
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "./uploads")


def save_upload(object_name: str, fileobj, content_type=None) -> str:
    """Save an upload and return the storage path to record in the DB."""
    if BUCKET:
        from google.cloud import storage  # credentials come from the VM service account
        blob = storage.Client().bucket(BUCKET).blob(object_name)
        blob.upload_from_file(fileobj, content_type=content_type)
        return f"gs://{BUCKET}/{object_name}"
    dest = os.path.join(UPLOAD_DIR, object_name)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as out:
        shutil.copyfileobj(fileobj, out)
    return dest


def safe_name(name: str | None) -> str:
    """A file name that can't escape its folder or break a URL."""
    import re
    base = os.path.basename((name or "file").replace("\\", "/"))
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .") or "file"
    return base[:120]


def read_upload(path: str) -> bytes:
    """Read a stored file back (gs://bucket/key or a local path)."""
    if path.startswith("gs://"):
        from google.cloud import storage
        bucket, _, key = path[5:].partition("/")
        return storage.Client().bucket(bucket).blob(key).download_as_bytes()
    root = os.path.realpath(UPLOAD_DIR)
    real = os.path.realpath(path)
    if not real.startswith(root + os.sep):
        raise FileNotFoundError(path)
    with open(real, "rb") as f:
        return f.read()
