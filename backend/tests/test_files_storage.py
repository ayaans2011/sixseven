import pytest
from bson import ObjectId
from types import SimpleNamespace
from fastapi import HTTPException

import routes.files as files


class FakeGridFSBucket:
    def __init__(self):
        self.data = {}
        self.metadata = {}
        self.file_id = ObjectId()

    def upload_from_stream(self, filename, data, metadata=None):
        self.data[self.file_id] = data
        self.metadata[self.file_id] = metadata or {}
        return self.file_id

    def open_download_stream(self, file_id):
        if file_id not in self.data:
            from gridfs.errors import NoFile
            raise NoFile("missing")
        return SimpleNamespace(read=lambda: self.data[file_id], metadata=self.metadata[file_id])


def test_put_and_get_use_mongodb_gridfs(monkeypatch):
    bucket = FakeGridFSBucket()
    monkeypatch.setattr(files, "_gridfs_bucket", lambda: bucket)
    stored = files._put("zeroaxis/uploads/user/file.pdf", b"pdf-bytes", "application/pdf")
    content, mime = files._get(stored["path"])
    assert content == b"pdf-bytes"
    assert mime == "application/pdf"
    assert stored["size"] == 9


def test_missing_gridfs_file_returns_404(monkeypatch):
    bucket = FakeGridFSBucket()
    monkeypatch.setattr(files, "_gridfs_bucket", lambda: bucket)
    with pytest.raises(HTTPException) as exc:
        files._get(str(ObjectId()))
    assert exc.value.status_code == 404


def test_legacy_attachment_without_emergent_key_returns_clear_503(monkeypatch):
    monkeypatch.delenv("EMERGENT_LLM_KEY", raising=False)
    with pytest.raises(HTTPException) as exc:
        files._get("zeroaxis/uploads/legacy/file.pdf")
    assert exc.value.status_code == 503
