"""What a Cricsheet release holds, to decide whether the site needs rebuilding.

The fingerprint covers each match file's name and checksum (CRC), not the zip's bytes,
so a release re-packed with the same matches does not count as new data.

    python -m etl.source_check ipl_json.zip     # prints JSON
"""
import hashlib
import json
import sys
import zipfile


def _match_files(zf):
    return sorted((i.filename, i.CRC) for i in zf.infolist() if i.filename.endswith(".json"))


def content_sha256(path):
    with zipfile.ZipFile(path) as zf:
        listing = "\n".join(f"{name} {crc:08x}" for name, crc in _match_files(zf))
    return hashlib.sha256(listing.encode()).hexdigest()


def describe(path):
    with zipfile.ZipFile(path) as zf:
        files = _match_files(zf)
        dates = []
        for name, _ in files:
            info = json.loads(zf.read(name)).get("info") or {}
            dates.append(str((info.get("dates") or [""])[0]))
    return {
        "content_sha256": content_sha256(path),
        "matches": len(files),
        "first_match": min(dates, default=None),
        "latest_match": max(dates, default=None),
    }


if __name__ == "__main__":
    print(json.dumps(describe(sys.argv[1])))
