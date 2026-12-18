"""Build the shareable dataset from the original local export, without provider request IDs."""

import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORIGINAL = "1801207fb0c84c1215384c57e1c9b215ef20c56391901b2310a31cfce9ab35f6"


def main():
    source = HERE.parent / "data/main.jsonl"
    if hashlib.sha256(source.read_bytes()).hexdigest() != ORIGINAL:
        raise ValueError("Expected the unmodified main export")
    dest = HERE / "main.jsonl.gz"
    with (
        source.open(encoding="utf-8") as src,
        dest.open("wb") as stream,
        gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=0, compresslevel=6) as out,
    ):
        for line in src:
            row = json.loads(line)
            del row["generation_id"]
            out.write((json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
    print(hashlib.sha256(dest.read_bytes()).hexdigest(), dest.name, sep="  ")


if __name__ == "__main__":
    main()
