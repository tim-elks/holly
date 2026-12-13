#!/usr/bin/env python3
import argparse
import hashlib
import shutil
import tarfile
import tempfile
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def export_data(source: Path, output: Path) -> None:
    if not (source / "chroma").is_dir():
        raise SystemExit("source does not contain /chroma")
    if not (source / "documents.db").is_file():
        raise SystemExit("source does not contain documents.db")
    with tempfile.TemporaryDirectory() as work:
        work_dir = Path(work)
        staging = work_dir / "rag-export"
        staging.mkdir()
        shutil.copytree(source / "chroma", staging / "chroma")
        shutil.copy2(source / "documents.db", staging / "documents.db")
        shutil.copy2(source / "documents.db-wal", staging / "documents.db-wal") if (source / "documents.db-wal").exists() else None
        shutil.copy2(source / "documents.db-shm", staging / "documents.db-shm") if (source / "documents.db-shm").exists() else None
        output.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(output, "w:gz") as archive:
            archive.add(staging, arcname="rag-export")
    checksum = output.with_suffix(output.suffix + ".sha256")
    checksum.write_text(f"{sha256(output)}  {output.name}\n")
    print(f"{output}\t{sha256(output)}")


def import_data(archive: Path, destination: Path) -> None:
    checksum = archive.with_suffix(archive.suffix + ".sha256")
    if not checksum.exists():
        raise SystemExit("missing checksum file")
    expected = checksum.read_text().strip().split()[0]
    actual = sha256(archive)
    if actual != expected:
        raise SystemExit("archive checksum mismatch")
    destination.mkdir(parents=True, exist_ok=True)
    staging = destination.parent / f".{destination.name}.import"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()
    with tarfile.open(archive, "r:gz") as package:
        package.extractall(staging, filter="data")
    exported = staging / "rag-export"
    if not (exported / "chroma").is_dir() or not (exported / "documents.db").is_file():
        raise SystemExit("invalid RAG archive")
    backup = destination.parent / f".{destination.name}.backup"
    if backup.exists():
        shutil.rmtree(backup)
    if destination.exists():
        destination.rename(backup)
    final = staging / "final"
    shutil.copytree(exported / "chroma", final / "chroma")
    shutil.copy2(exported / "documents.db", final / "documents.db")
    for name in ("documents.db-wal", "documents.db-shm"):
        if (exported / name).exists():
            shutil.copy2(exported / name, final / name)
    final.rename(destination)
    shutil.rmtree(staging)
    print("import complete")


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    export = sub.add_parser("export")
    export.add_argument("source", type=Path)
    export.add_argument("output", type=Path)
    import_parser = sub.add_parser("import")
    import_parser.add_argument("archive", type=Path)
    import_parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.command == "export":
        export_data(args.source, args.output)
    else:
        import_data(args.archive, args.destination)


if __name__ == "__main__":
    main()
