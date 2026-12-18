"""Package the final evidence and verify its SHA-256 manifest against the ZIP."""
import argparse
import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def package(source, archive):
    if archive.resolve().is_relative_to(source.resolve()):
        raise ValueError("Create the archive outside the evidence directory")
    manifest = source / "SHA256SUMS.txt"
    files = sorted(path for path in source.rglob("*") if path.is_file() and path != manifest)
    hashes = {}
    for path in files:
        with path.open("rb") as stream:
            hashes[path.relative_to(source).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest.write_text("".join(f"{digest}  {name}\n" for name,digest in hashes.items()), encoding="utf-8")
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=8) as bundle:
        for path in [*files, manifest]:
            bundle.write(path, path.relative_to(source).as_posix())
    with ZipFile(archive) as bundle:
        assert bundle.testzip() is None
        assert set(bundle.namelist()) == hashes.keys() | {manifest.name}
        for name, digest in hashes.items():
            assert hashlib.sha256(bundle.read(name)).hexdigest() == digest, name
    with archive.open("rb") as file:
        archive_hash = hashlib.file_digest(file,"sha256").hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{archive_hash}  {archive.name}\n", encoding="utf-8")
    print(f"{len(files)} verified files, SHA-256 {archive_hash}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    package(args.source, args.archive)
