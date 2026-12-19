"""Drive commands: files (list/get/create/update/delete), folders, download."""

from __future__ import annotations

import os
from contextlib import ExitStack
from pathlib import Path
from typing import Optional

import click
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from .auth import build_service
from .output import emit, emit_error


def _service():
    return build_service("drive", "v3")


def _call(fn, *args, **kwargs):
    try:
        return fn.execute()
    except HttpError as e:
        emit_error(f"Drive API error {e.resp.status}: {e.content.decode('utf-8', 'replace')}")


# Fields returned for file metadata (keeps responses small and predictable).
FILE_FIELDS = ("id,name,mimeType,size,createdTime,modifiedTime,trashed,"
               "parents,webViewLink,md5Checksum")


def _file_meta(f: dict) -> dict:
    return {k: f.get(k) for k in ("id", "name", "mimeType", "size", "createdTime",
                                  "modifiedTime", "trashed", "parents", "webViewLink")}


@click.group()
def drive():
    """Google Drive: files, folders and downloads."""


@drive.group("files")
def files():
    """Manage Drive files."""


@files.command("list")
@click.option("--folder-id", default=None, help="List only files in this folder.")
@click.option("--query", default=None, help="Drive query (e.g. \"name contains 'report'\").")
@click.option("--max-results", default=50, show_default=True)
def list_files(folder_id: Optional[str], query: Optional[str], max_results: int):
    """List files (in a folder, or matching a query)."""
    svc = _service()
    if folder_id:
        q = f"'{folder_id}' in parents and trashed = false"
    elif query:
        q = f"{query} and trashed = false"
    else:
        q = "trashed = false"
    res = _call(svc.files().list(q=q, fields=f"nextPageToken,files({FILE_FIELDS})",
                                 pageSize=max_results))
    emit({"files": [_file_meta(f) for f in res.get("files", [])],
          "nextPageToken": res.get("nextPageToken")})


@files.command("get")
@click.argument("file_id")
def get_file(file_id: str):
    """Get a file's metadata."""
    svc = _service()
    res = _call(svc.files().get(fileId=file_id, fields=FILE_FIELDS))
    emit(_file_meta(res))


@files.command("create")
@click.option("--name", required=True, help="File name (include extension).")
@click.option("--folder-id", default=None, help="Parent folder ID.")
@click.option("--content", default=None, help="Text content to write (for text files).")
@click.option("--mimeType", default=None, help="MIME type (default inferred from name).")
def create_file(name: str, folder_id: Optional[str], content: Optional[str],
                mime_type: Optional[str]):
    """Create a file (with optional text content) or an empty placeholder."""
    svc = _service()
    meta: dict = {"name": name}
    if folder_id:
        meta["parents"] = [folder_id]

    if content is not None:
        from googleapiclient.http import MediaFileUpload
        import tempfile

        fd, tmp = tempfile.mkstemp(suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
            media = MediaFileUpload(tmp, mimetype=mime_type or "text/plain", resumable=False)
            res = _call(svc.files().create(body=meta, media_body=media))
        finally:
            os.remove(tmp)
    else:
        if mime_type:
            meta["mimeType"] = mime_type
        res = _call(svc.files().create(body=meta))
    emit(_file_meta(res))


@files.command("update")
@click.argument("file_id")
@click.option("--name", default=None, help="New file name.")
@click.option("--folder-id", default=None, help="Move to this folder (replaces parents).")
def update_file(file_id: str, name: Optional[str], folder_id: Optional[str]):
    """Rename a file and/or move it to another folder."""
    svc = _service()
    body: dict = {}
    if name is not None:
        body["name"] = name
    if folder_id is not None:
        body["parents"] = [folder_id]
    if not body:
        emit_error("Provide --name and/or --folder-id.")
    res = _call(svc.files().update(fileId=file_id, body=body, fields=FILE_FIELDS))
    emit(_file_meta(res))


@files.command("delete")
@click.argument("file_id")
def delete_file(file_id: str):
    """Permanently delete a file."""
    svc = _service()
    _call(svc.files().delete(fileId=file_id))
    emit({"deleted": file_id})


@drive.group("folders")
def folders():
    """Manage Drive folders."""


@folders.command("create")
@click.option("--name", required=True)
@click.option("--parent-id", default=None, help="Parent folder ID (root if omitted).")
def create_folder(name: str, parent_id: Optional[str]):
    """Create a folder."""
    svc = _service()
    meta: dict = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
    if parent_id:
        meta["parents"] = [parent_id]
    res = _call(svc.files().create(body=meta, fields=FILE_FIELDS))
    emit(_file_meta(res))


@folders.command("list")
@click.option("--parent-id", default=None, help="List folders inside this folder.")
def list_folders(parent_id: Optional[str]):
    """List folders (in a parent, or top-level)."""
    svc = _service()
    q = "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    if parent_id:
        q += f" and '{parent_id}' in parents"
    res = _call(svc.files().list(q=q, fields=f"nextPageToken,files({FILE_FIELDS})",
                                 pageSize=100))
    emit({"folders": [_file_meta(f) for f in res.get("files", [])],
          "nextPageToken": res.get("nextPageToken")})


def _download_path(name: Optional[str], file_id: str, out: Optional[str]) -> Path:
    """Validate the destination and return a path relative to the cwd."""
    if out is None:
        name = name or file_id
        if (not isinstance(name, str) or name in ("", ".", "..")
                or "/" in name or "\\" in name):
            emit_error("Unsafe Drive filename; provide a safe filename with --out.")
        out = name

    if not out or "\x00" in out or os.path.basename(out) in ("", ".", ".."):
        emit_error("Invalid download filename.")

    dest = Path(out)
    if dest.is_absolute():
        try:
            dest = dest.relative_to(Path.cwd())
        except ValueError:
            emit_error("Download destination must be inside the working directory.")
    if not dest.parts:
        emit_error("Invalid download filename.")
    if ".." in dest.parts:
        emit_error("Download destination must not contain '..' path components.")
    return dest


def _write_download(request, dest: Path):
    """Create a new file within cwd without following symlinks."""
    # Open each parent relative to its already-open directory, so a symlink
    # substituted between path validation and file creation cannot redirect us.
    with ExitStack() as stack:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        directory_fd = os.open(".", flags)
        stack.callback(os.close, directory_fd)
        for parent in dest.parts[:-1]:
            directory_fd = os.open(parent, flags, dir_fd=directory_fd)
            stack.callback(os.close, directory_fd)

        # O_EXCL atomically refuses existing files, including symlinks and hard links.
        fd = os.open(dest.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                     mode=0o600, dir_fd=directory_fd)
        try:
            with os.fdopen(fd, "wb") as fh:
                _call_dl(request, fh)
        except BaseException:
            # Failed downloads must not leave a partial file blocking retries.
            os.unlink(dest.name, dir_fd=directory_fd)
            raise


@drive.command("download")
@click.argument("file_id")
@click.option("--out", default=None, help="New file path inside cwd (default: Drive filename).")
def download(file_id: str, out: Optional[str]):
    """Download to a new file inside the working directory (no symlinks or overwrites)."""
    svc = _service()
    meta = _call(svc.files().get(fileId=file_id, fields="name,mimeType"))
    dest = _download_path(meta.get("name"), file_id, out)

    request = svc.files().get_media(fileId=file_id)
    try:
        _write_download(request, dest)
    except FileExistsError:
        emit_error(f"Download destination already exists: {str(dest)!r}")
    except OSError as e:
        emit_error(f"Could not write download to {str(dest)!r}: {e}")
    emit({"fileId": file_id, "name": meta.get("name"),
          "savedTo": out if out is not None else str(dest)})


def _call_dl(request, fh):
    try:
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    except HttpError as e:
        emit_error(f"Drive download error {e.resp.status}: "
                   f"{e.content.decode('utf-8', 'replace')}")
