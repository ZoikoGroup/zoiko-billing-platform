"""Local e2e helper: read an accounting-export ZIP, check every file against the manifest hashes, print a JSON summary.
Usage: python -I verify_export_zip.py <zip>. Reads nothing but the given file."""
import csv
import hashlib
import io
import json
import sys
import zipfile


def main(path):
    z = zipfile.ZipFile(path)
    names = z.namelist()
    manifest = json.loads(z.read("manifest.json"))
    files = manifest.get("files") or manifest.get("file_hashes") or {}
    if isinstance(files, list):
        files = {f.get("name") or f.get("file"): f.get("sha256") for f in files}
    mismatches, checked = [], 0
    for name, digest in files.items():
        if name not in names:
            mismatches.append(f"{name}: listed in the manifest but missing")
            continue
        checked += 1
        actual = hashlib.sha256(z.read(name)).hexdigest()
        if isinstance(digest, dict):
            digest = digest.get("sha256")
        if actual != digest:
            mismatches.append(f"{name}: {actual} != {digest}")
    counts = {"invoice": 0, "credit_note": 0, "debit_note": 0, "payment": 0}
    seller_ids = set()
    for n in names:
        if n.endswith("documents.csv"):
            for row in csv.DictReader(io.StringIO(z.read(n).decode("utf-8"))):
                counts[row.get("record_type")] = counts.get(row.get("record_type"), 0) + 1
                sid = row.get("seller_entity_id")
                seller_ids.add(int(sid) if sid not in (None, "", "None") else None)
    print(json.dumps({"files": names, "hashes_match": not mismatches and checked > 0, "checked": checked, "mismatches": mismatches,
                      "documents": counts, "seller_ids": sorted(seller_ids, key=lambda x: (x is None, x)),
                      "manifest_keys": sorted(manifest.keys())}))


if __name__ == "__main__":
    main(sys.argv[1])
