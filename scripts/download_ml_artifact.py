"""Download and verify the immutable ML artifact pinned by ml-artifact.lock.json."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOCK = REPO_ROOT / "ml-artifact.lock.json"
DEFAULT_OUT = REPO_ROOT / "ml-artifact"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_GIT_SHA = re.compile(r"^[0-9a-f]{40}$")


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

    dl_headers = dict(headers)
    dl_headers["Accept"] = "application/octet-stream"
    dl_req = urllib.request.Request(asset["url"], headers=dl_headers)
    with urllib.request.urlopen(dl_req, timeout=120) as resp:
        return resp.read()


def _safe_extract(archive_bytes: bytes, out_dir: Path) -> None:
    members_seen: set[str] = set()
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                raise RuntimeError(f"Từ chối mục không phải tệp thường trong gói: {member.name}")
            name = Path(member.name).name
            if name != member.name or name in ("", ".", "..") or name in members_seen:
                raise RuntimeError(f"Tên tệp không hợp lệ hoặc trùng trong gói: {member.name}")
            members_seen.add(name)
            extracted = tf.extractfile(member)
            if extracted is None:
                raise RuntimeError(f"Không đọc được tệp trong gói: {member.name}")
            (out_dir / name).write_bytes(extracted.read())


def _verify_lock_and_manifest(lock: dict, manifest: dict) -> None:
    required_lock = {
        "repository", "releaseTag", "assetName", "sha256", "sizeBytes",
        "modelName", "modelVersion", "status", "sourceSha", "manifestFiles",
    }
    if not isinstance(lock, dict) or not required_lock <= set(lock):
        raise RuntimeError("ml-artifact.lock.json thiếu metadata bắt buộc.")
    if not _SHA256.fullmatch(str(lock["sha256"])):
        raise RuntimeError("SHA-256 trong ml-artifact.lock.json không hợp lệ.")
    if not isinstance(lock["sizeBytes"], int) or lock["sizeBytes"] <= 0:
        raise RuntimeError("Kích thước artifact trong lock không hợp lệ.")
    if not _GIT_SHA.fullmatch(str(lock["sourceSha"])):
        raise RuntimeError("sourceSha trong ml-artifact.lock.json không hợp lệ.")
    if not isinstance(lock["manifestFiles"], dict) or not lock["manifestFiles"]:
        raise RuntimeError("manifestFiles trong ml-artifact.lock.json không hợp lệ.")
    for filename, expected in lock["manifestFiles"].items():
        if not isinstance(filename, str) or not _SHA256.fullmatch(str(expected)):
            raise RuntimeError("Checksum file trong ml-artifact.lock.json không hợp lệ.")

    if not isinstance(manifest, dict) or manifest.get("schemaVersion") != 2:
        raise RuntimeError("Manifest thiếu schemaVersion=2.")
    expected_identity = {
        "name": lock["modelName"],
        "version": lock["modelVersion"],
        "status": lock["status"],
    }
    for key, expected in expected_identity.items():
        if manifest.get(key) != expected:
            raise RuntimeError(f"Manifest {key} không khớp ml-artifact.lock.json.")
    manifest_source_sha = manifest.get("sourceSha")
    if not _GIT_SHA.fullmatch(str(manifest_source_sha or "")):
        raise RuntimeError("sourceSha trong manifest không hợp lệ.")
    if manifest_source_sha != lock["sourceSha"]:
        raise RuntimeError("sourceSha trong manifest không khớp sourceSha đã ghim trong lock.")
    dataset = manifest.get("dataset")
    if (
        not isinstance(dataset, dict)
        or not isinstance(dataset.get("version"), str)
        or not dataset["version"].strip()
        or not _SHA256.fullmatch(str(dataset.get("sha256", "")))
    ):
        raise RuntimeError("Manifest thiếu dataset version/SHA-256 hợp lệ.")
    if manifest.get("files") != lock["manifestFiles"]:
        raise RuntimeError("Danh sách checksum trong manifest không khớp lock.")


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
            lock["repository"], lock["releaseTag"], lock["assetName"], token
        )

    actual_sha = _sha256_bytes(archive_bytes)
    if actual_sha != lock.get("sha256"):
        raise RuntimeError(
            f"SHA-256 gói artifact không khớp: thực tế={actual_sha}, kỳ vọng={lock.get('sha256')}"
        )
    if len(archive_bytes) != lock.get("sizeBytes"):
        raise RuntimeError(
            f"Kích thước artifact không khớp: thực tế={len(archive_bytes)}, "
            f"kỳ vọng={lock.get('sizeBytes')}"
        )

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _safe_extract(archive_bytes, out_dir)

    manifest_path = out_dir / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("Thiếu manifest.json sau khi giải nén.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    _verify_lock_and_manifest(lock, manifest)

    for fname, expected_sha in lock["manifestFiles"].items():
        fpath = out_dir / fname
        if not fpath.is_file():
            raise RuntimeError(f"Thiếu tệp {fname} sau khi giải nén.")
        if _sha256_bytes(fpath.read_bytes()) != expected_sha:
            raise RuntimeError(f"SHA-256 của {fname} không khớp ml-artifact.lock.json.")

    return {
        "outDir": str(out_dir),
        "modelVersion": f"{lock['modelName']}@{lock['modelVersion']}",
        "status": lock["status"],
        "sourceSha": lock["sourceSha"],
        "artifactSourceSha": manifest["sourceSha"],
        "datasetVersion": manifest["dataset"]["version"],
        "datasetSha256": manifest["dataset"]["sha256"],
        "archiveSha256": actual_sha,
        "archiveSizeBytes": len(archive_bytes),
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
