import hashlib
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

ASSET_ROOT = (
    PROJECT_ROOT
    / "fixtures"
    / "aleph-t04"
    / "t04-real-information-board-public-v1"
)

manifest_path = ASSET_ROOT / "asset-manifest.json"

with manifest_path.open("r", encoding="utf-8") as f:
    manifest = json.load(f)

print("=" * 60)
print("ALEPH T04 Asset Integrity Verification")
print("=" * 60)
print("Package ID:", manifest["package_id"])
print("Hash Algorithm:", manifest["hash_algorithm"])
print()

passed = 0
failed = 0

for item in manifest["files"]:
    path = ASSET_ROOT / item["path"]

    if not path.is_file():
        print(f"[FAIL] {item['path']} - File not found")
        failed += 1
        continue

    content = path.read_bytes()

    actual_hash = hashlib.sha256(content).hexdigest()
    expected_hash = item["sha256"]

    actual_size = len(content)
    expected_size = item["bytes"]

    if actual_hash == expected_hash and actual_size == expected_size:
        print(f"[PASS] {item['path']}")
        print(f"       SHA256: {actual_hash}")
        passed += 1
    else:
        print(f"[FAIL] {item['path']}")
        print(f"       Expected hash: {expected_hash}")
        print(f"       Actual hash:   {actual_hash}")
        print(f"       Expected size: {expected_size}")
        print(f"       Actual size:   {actual_size}")
        failed += 1

print()
print("=" * 60)
print(f"Total : {passed + failed}")
print(f"Passed: {passed}")
print(f"Failed: {failed}")
print("=" * 60)

if failed == 0 and passed == 17:
    print("[SUCCESS] All official assets verified.")
    sys.exit(0)
else:
    print("[ERROR] Asset verification failed.")
    sys.exit(1)
