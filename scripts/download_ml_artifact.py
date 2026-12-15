"""Tải và giải nén artifact ML đã ghim SHA-256 trong `ml-artifact.lock.json`.

Dùng trong CI trước khi build Docker hoặc tại local để lấy đúng bản artifact đã duyệt.
Hỗ trợ tải từ GitHub Release (dùng `GITHUB_TOKEN` với kho riêng) hoặc từ tệp nén cục bộ
qua `--local-archive`. Luôn kiểm SHA-256 của gói nén và từng tệp bên trong trước khi xong.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import tarfile
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOCK = REPO_ROOT / "ml-artifact.lock.json"
DEFAULT_OUT = REPO_ROOT / "ml-artifact"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _download_from_github_release(repo: str, tag: str, asset_name: str, token: str | None) -> bytes:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "supportflow-ai-artifact-downloader",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    release_url = f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
    req = urllib.request.Request(release_url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        release = json.loads(resp.read().decode("utf-8"))

    assets = release.get("assets") or []
    asset = next((a for a in assets if a.get("name") == asset_name), None)
    if asset is None:
        raise RuntimeError(f"Không tìm thấy asset {asset_name!r} trong release {tag!r} của {repo}")

    asset_url = asset["url"]
    dl_headers = dict(headers)
    dl_headers["Accept"] = "application/octet-stream"
    dl_req = urllib.request.Request(asset_url, headers=dl_headers)
    with urllib.request.urlopen(dl_req, timeout=120) as resp:
        return resp.read()


def _safe_extract(archive_bytes: bytes, out_dir: Path) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                raise RuntimeError(f"Từ chối mục không phải tệp thường trong gói: {member.name}")
            name = Path(member.name).name
            if name != member.name or name in ("", ".", ".."):
                raise RuntimeError(f"Tên tệp không hợp lệ trong gói: {member.name}")
            extracted = tf.extractfile(member)
            if extracted is None:
                raise RuntimeError(f"Không đọc được tệp trong gói: {member.name}")
            (out_dir / name).write_bytes(extracted.read())


def download_and_verify(
    lock_path: Path,
    out_dir: Path,
    *,
    local_archive: Path | None = None,
    token: str | None = None,
) -> dict:
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if local_archive is not None:
        archive_bytes = local_archive.read_bytes()
    else:
        archive_bytes = _download_from_github_release(
            lock["repository"],
            lock["releaseTag"],
            lock["assetName"],
            token,
        )

    actual_sha = _sha256_bytes(archive_bytes)
    if actual_sha != lock["sha256"]:
        raise RuntimeError(
            f"SHA-256 gói artifact không khớp: thực tế={actual_sha}, kỳ vọng={lock['sha256']}"
        )

    _safe_extract(archive_bytes, out_dir)

    manifest_path = out_dir / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("Thiếu manifest.json sau khi giải nén.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for fname, expected_sha in lock["manifestFiles"].items():
        fpath = out_dir / fname
        if not fpath.is_file():
            raise RuntimeError(f"Thiếu tệp {fname} sau khi giải nén.")
        if _sha256_bytes(fpath.read_bytes()) != expected_sha:
            raise RuntimeError(f"SHA-256 của {fname} không khớp ml-artifact.lock.json.")
        if manifest.get("files", {}).get(fname) != expected_sha:
            raise RuntimeError(f"SHA-256 của {fname} trong manifest.json không khớp lock.")

    return {
        "outDir": str(out_dir),
        "modelVersion": f"{lock['modelName']}@{lock['modelVersion']}",
        "archiveSha256": actual_sha,
        "filesVerified": sorted(lock["manifestFiles"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--local-archive", type=Path, default=None)
    args = parser.parse_args()
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    result = download_and_verify(
        args.lock, args.out_dir, local_archive=args.local_archive, token=token
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
