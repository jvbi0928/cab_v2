"""Recover all verified 308-GB-volume archives with one privileged action.

The October cold archives were copied and audited, but the 62-directory final
retirement did not complete before reboot.  Reboot also removes their read-only
bind mounts.  This recovery consumes only existing immutable markers/manifests:

1. prepare an exact 72-path plan as the owner;
2. in one pkexec process mount the fixed UUID, rehash every archive copy and
   every remaining local hold, restore all read-only bind mounts, then remove
   only byte-verified duplicate holds;
3. leave per-directory and batch receipts.

No repository, current output, solver input, account state, Codex session,
credential, configuration or live database is in scope.  After recovery, the
owner removes only two exact regenerable Codex cache directories.  There is no
recursive deletion of a broad root.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys


OWNER_UID = 1000
OWNER_GID = 1000
DEVICE = Path("/dev/sda3")
UUID = "1A807FBB807F9C47"
VOLUME = Path("/media/gts/1A807FBB807F9C47")
OUTPUT = Path("/home/gts/ClothBenchAgent/output")
RECORDS = Path("/home/gts/ClothBenchAgent_archive_records")
RECOVERY = RECORDS / "recovery_20261103"
PLAN = RECOVERY / "plan_v2.json"
COMPLETION = RECOVERY / "completion.json"
EXPECTED_MARKERS = 72
CODEX_CACHE_TARGETS = (
    Path("/home/gts/.codex/.tmp/plugins"),
    Path("/home/gts/.codex/cache/remote_plugin_catalog"),
)


def digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path, limit=8 * 1024**2):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("missing, redirected or oversized JSON: " + str(path))
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    try:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        if path.read_text(encoding="utf-8") != payload:
            raise ValueError("immutable recovery record changed: " + str(path))
    if os.geteuid() == 0:
        os.chown(str(path), OWNER_UID, OWNER_GID)


def under(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def safe_relative(value):
    if not isinstance(value, str):
        raise ValueError("manifest path must be text")
    relative = PurePosixPath(value)
    if (not value or value == "." or "\\" in value or relative.is_absolute() or
            ".." in relative.parts or str(relative) != value):
        raise ValueError("unsafe manifest path: " + value)
    return relative


def regular_directory(path):
    path = Path(path)
    if path.is_symlink() or not path.is_dir():
        raise ValueError("missing or redirected directory: " + str(path))
    return path


def marker_item(marker_path):
    marker_path = Path(marker_path)
    source = marker_path.parent
    if source.parent != OUTPUT or source.is_symlink() or set(source.iterdir()) != {marker_path}:
        raise ValueError("archive placeholder is not isolated: " + str(source))
    marker = load_json(marker_path)
    if set(marker) != {"archive", "record", "instruction"}:
        raise ValueError("unexpected archive marker fields: " + str(marker_path))
    archive = Path(marker["archive"])
    record = Path(marker["record"])
    if (not under(archive, VOLUME / "ClothBenchAgent_archive") or
            not under(record, RECORDS) or archive.name != source.name or
            record.name != source.name + ".manifest.json"):
        raise ValueError("archive marker redirects its fixed target: " + str(marker_path))
    manifest = load_json(record, limit=32 * 1024**2)
    required = {"schema_version", "source", "destination", "volume_uuid", "inventory", "bytes"}
    if (not required.issubset(manifest) or manifest["source"] != str(source) or
            manifest["destination"] != str(archive) or manifest["volume_uuid"] != UUID or
            not isinstance(manifest["inventory"], dict)):
        raise ValueError("manifest identity mismatch: " + str(record))
    for relative in manifest["inventory"]:
        safe_relative(relative)
    copied = record.with_name(source.name + ".copied.json")
    copied_value = load_json(copied)
    if (copied_value.get("verified") is not True or
            copied_value.get("manifest_sha256") != digest_file(record)):
        raise ValueError("copy receipt does not bind current manifest: " + str(copied))
    hold = record.parent / "hold" / source.name
    retired = record.with_name(source.name + ".retired.json")
    if hold.exists():
        regular_directory(hold)
        if retired.exists():
            raise ValueError("both local hold and retired receipt exist: " + source.name)
        audit_path = record.parent / "post_mount_audit.json"
        audit = load_json(audit_path, limit=32 * 1024**2)
        finding = audit.get("findings", {}).get(source.name, {})
        if (audit.get("passed") is not True or
                finding.get("manifest_sha256") != digest_file(record) or
                finding.get("full_content_verified") is not True):
            raise ValueError("prior independent audit is incomplete: " + source.name)
        state = "held"
    else:
        value = load_json(retired)
        if (value.get("original_duplicate_removed") is not True or
                value.get("recoverable_copy") != str(archive)):
            raise ValueError("missing valid retired receipt: " + source.name)
        state = "retired"
    return {
        "name": source.name,
        "source": str(source),
        "archive": str(archive),
        "record": str(record),
        "record_sha256": digest_file(record),
        "hold": str(hold),
        "retired": str(retired),
        "state": state,
        "bytes": manifest["bytes"],
    }


def prepare():
    if os.geteuid() != OWNER_UID:
        raise ValueError("recovery plan must be prepared by the workspace owner")
    if COMPLETION.exists():
        print(json.dumps(load_json(COMPLETION), ensure_ascii=False), flush=True)
        return
    markers = sorted(OUTPUT.glob("*/ARCHIVE_MOUNT_REQUIRED.json"))
    if len(markers) != EXPECTED_MARKERS:
        raise ValueError("expected exactly {} archive placeholders, found {}".format(
            EXPECTED_MARKERS, len(markers)))
    items = [marker_item(path) for path in markers]
    names = [item["name"] for item in items]
    if len(names) != len(set(names)):
        raise ValueError("duplicate archive placeholder names")
    plan = {
        "schema_version": "archive-recovery-plan-v1",
        "volume_uuid": UUID,
        "device": str(DEVICE),
        "script_sha256": digest_file(Path(__file__).resolve()),
        "items": items,
        "held_directories": sum(item["state"] == "held" for item in items),
        "retired_directories": sum(item["state"] == "retired" for item in items),
        "held_bytes": sum(item["bytes"] for item in items if item["state"] == "held"),
        "scope": "Restore exact existing archive paths and retire only reverified local duplicates.",
    }
    if plan["held_directories"] != 62 or plan["retired_directories"] != 10:
        raise ValueError("unexpected recovery state split")
    write_new(PLAN, plan)
    print(json.dumps({"plan": str(PLAN), "plan_sha256": digest_file(PLAN),
                      "archives": len(items), "held": plan["held_directories"],
                      "held_bytes": plan["held_bytes"]}, ensure_ascii=False), flush=True)


def volume_ready():
    uuid = subprocess.check_output(
        ["/usr/bin/lsblk", "-no", "UUID", str(DEVICE)], universal_newlines=True).strip()
    if uuid != UUID:
        raise ValueError("308-GB volume UUID changed")
    row = subprocess.check_output(
        ["/usr/bin/findmnt", "-rn", "-o", "SOURCE,FSTYPE,OPTIONS", "--target", str(VOLUME)],
        universal_newlines=True).splitlines()[0].split()
    if row[0] != str(DEVICE) or row[1] != "fuseblk" or "rw" not in row[2].split(","):
        raise ValueError("expected fixed archive volume mounted read-write")


def mount_volume():
    uuid = subprocess.check_output(
        ["/usr/bin/lsblk", "-no", "UUID", str(DEVICE)], universal_newlines=True).strip()
    if uuid != UUID:
        raise ValueError("refusing unexpected block device")
    VOLUME.parent.mkdir(parents=True, exist_ok=True)
    VOLUME.mkdir(exist_ok=True)
    existing = subprocess.run(
        ["/usr/bin/findmnt", "-rn", "--mountpoint", str(VOLUME)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    if existing.returncode != 0:
        subprocess.run([
            "/usr/bin/mount", "-t", "ntfs-3g", "-o",
            "uid=1000,gid=1000,umask=0022,windows_names", str(DEVICE), str(VOLUME)
        ], check=True)
    volume_ready()


def expected_content(manifest):
    result = {}
    for relative, entry in manifest["inventory"].items():
        safe_relative(relative)
        if entry.get("type") == "directory":
            result[relative] = {"type": "directory"}
        elif (entry.get("type") == "file" and type(entry.get("bytes")) is int and
              isinstance(entry.get("sha256"), str) and len(entry["sha256"]) == 64):
            result[relative] = {"type": "file", "bytes": entry["bytes"],
                                "sha256": entry["sha256"]}
        else:
            raise ValueError("invalid manifest inventory entry: " + relative)
    return result


def verify_tree(root, manifest):
    root = regular_directory(root)
    expected = expected_content(manifest)
    seen = set()
    for directory, dirs, files in os.walk(str(root), followlinks=False):
        dirs.sort()
        files.sort()
        for name in dirs + files:
            path = Path(directory) / name
            before = path.lstat()
            relative = path.relative_to(root).as_posix()
            if relative not in expected:
                raise ValueError("unexpected archive entry: " + str(path))
            wanted = expected[relative]
            if stat.S_ISDIR(before.st_mode):
                actual = {"type": "directory"}
            elif stat.S_ISREG(before.st_mode):
                actual = {"type": "file", "bytes": before.st_size,
                          "sha256": digest_file(path)}
                after = path.lstat()
                if (before.st_size, before.st_mtime_ns, before.st_ino) != (
                        after.st_size, after.st_mtime_ns, after.st_ino):
                    raise ValueError("file changed while hashing: " + str(path))
            else:
                raise ValueError("symlink or special archive entry: " + str(path))
            if actual != wanted:
                raise ValueError("archive content mismatch: " + str(path))
            seen.add(relative)
    if seen != set(expected):
        missing = sorted(set(expected) - seen)
        raise ValueError("missing archive entries under {}: {}".format(root, missing[:5]))


def validated_plan(expected_digest):
    if digest_file(PLAN) != expected_digest:
        raise ValueError("recovery plan digest changed")
    plan = load_json(PLAN, limit=4 * 1024**2)
    if (plan.get("schema_version") != "archive-recovery-plan-v1" or
            plan.get("script_sha256") != digest_file(Path(__file__).resolve()) or
            plan.get("volume_uuid") != UUID or plan.get("device") != str(DEVICE) or
            len(plan.get("items", [])) != EXPECTED_MARKERS):
        raise ValueError("recovery plan identity mismatch")
    return plan


def validate_item(item):
    if set(item) != {"name", "source", "archive", "record", "record_sha256",
                     "hold", "retired", "state", "bytes"}:
        raise ValueError("unknown recovery item fields")
    source = Path(item["source"])
    archive = Path(item["archive"])
    record = Path(item["record"])
    if (source.parent != OUTPUT or source.name != item["name"] or
            not under(archive, VOLUME / "ClothBenchAgent_archive") or
            archive.name != item["name"] or not under(record, RECORDS) or
            record.name != item["name"] + ".manifest.json" or
            Path(item["hold"]) != record.parent / "hold" / item["name"] or
            Path(item["retired"]) != record.with_name(item["name"] + ".retired.json") or
            digest_file(record) != item["record_sha256"]):
        raise ValueError("recovery item redirected: " + item["name"])
    manifest = load_json(record, limit=32 * 1024**2)
    if (manifest["source"] != str(source) or manifest["destination"] != str(archive) or
            manifest["volume_uuid"] != UUID or manifest["bytes"] != item["bytes"]):
        raise ValueError("manifest no longer matches plan: " + item["name"])
    return source, archive, record, manifest


def readonly_mount(source, archive):
    subprocess.run(["/usr/bin/mount", "--bind", str(archive), str(source)], check=True)
    try:
        subprocess.run(["/usr/bin/mount", "-o", "remount,bind,ro", str(source)], check=True)
    except BaseException:
        subprocess.run(["/usr/bin/umount", str(source)], check=False)
        raise
    if not os.path.ismount(str(source)) or not os.path.samefile(str(source), str(archive)):
        raise ValueError("bind mount identity mismatch: " + str(source))
    options = subprocess.check_output(
        ["/usr/bin/findmnt", "-rn", "-o", "OPTIONS", "--mountpoint", str(source)],
        universal_newlines=True).strip().split(",")
    if "ro" not in options:
        raise ValueError("archive bind is not read-only: " + str(source))


def delete_verified_hold(item, manifest):
    hold = Path(item["hold"])
    retired = Path(item["retired"])
    if item["state"] == "retired":
        if hold.exists():
            raise ValueError("retired item regained a local hold: " + item["name"])
        return 0
    regular_directory(hold)
    expected = expected_content(manifest)
    # verify_tree already established exact equality. Remove only the manifest's
    # explicit files and directories, never a broad recursive root.
    for relative, entry in sorted(expected.items()):
        if entry["type"] == "file":
            path = hold.joinpath(*PurePosixPath(relative).parts)
            if path.is_symlink() or not path.is_file():
                raise ValueError("verified hold changed before retirement: " + str(path))
            path.unlink()
    for relative, entry in sorted(
            expected.items(), key=lambda pair: len(PurePosixPath(pair[0]).parts), reverse=True):
        if entry["type"] == "directory":
            hold.joinpath(*PurePosixPath(relative).parts).rmdir()
    hold.rmdir()
    write_new(retired, {"original_duplicate_removed": True,
                        "recoverable_copy": item["archive"],
                        "bytes_relocated": item["bytes"],
                        "recovery_plan_sha256": digest_file(PLAN)})
    return item["bytes"]


def privileged(expected_digest):
    if os.geteuid() != 0 or os.environ.get("PKEXEC_UID") != str(OWNER_UID):
        raise ValueError("one explicit owner-approved pkexec session required")
    plan = validated_plan(expected_digest)
    mount_volume()
    before = os.statvfs("/")
    validated = []
    print("Mounted fixed 308-GB volume; starting full content verification", flush=True)
    for index, item in enumerate(plan["items"], 1):
        source, archive, record, manifest = validate_item(item)
        if os.path.ismount(str(source)):
            raise ValueError("source unexpectedly mounted before recovery: " + str(source))
        marker = source / "ARCHIVE_MOUNT_REQUIRED.json"
        marker_item(marker)
        verify_tree(archive, manifest)
        if item["state"] == "held":
            verify_tree(item["hold"], manifest)
        validated.append((item, source, archive, manifest))
        print("Verified {}/{}: {}".format(index, len(plan["items"]), item["name"]), flush=True)
    created = []
    try:
        for item, source, archive, manifest in validated:
            readonly_mount(source, archive)
            created.append(source)
        released = 0
        for index, (item, source, archive, manifest) in enumerate(validated, 1):
            if not os.path.samefile(str(source), str(archive)):
                raise ValueError("archive identity changed after binding: " + item["name"])
            released += delete_verified_hold(item, manifest)
            print("Published/retired {}/{}: {}".format(index, len(validated), item["name"]), flush=True)
    except BaseException:
        # Keep successful read-only publications. Never restore a partially
        # retired broad tree or remove archive data on error.
        raise
    subprocess.run(["/bin/sync", "-f", str(VOLUME)], check=True)
    after = os.statvfs("/")
    completion = {
        "schema_version": "archive-recovery-completion-v1",
        "status": "COMPLETED_BYTE_REVERIFIED_READ_ONLY_PUBLICATION",
        "plan_sha256": expected_digest,
        "volume_uuid": UUID,
        "directories": len(validated),
        "held_directories_retired": plan["held_directories"],
        "local_duplicate_bytes_released": released,
        "root_free_bytes_before": before.f_bavail * before.f_frsize,
        "root_free_bytes_after": after.f_bavail * after.f_frsize,
        "all_original_paths_read_only": True,
        "scope": "Storage recovery only; no simulation, source, configuration or scientific verdict changed.",
    }
    write_new(COMPLETION, completion)
    print(json.dumps(completion, ensure_ascii=False), flush=True)


def cleanup_codex_cache():
    """Remove only regenerable caches; preserve sessions, auth and live DBs."""
    if os.geteuid() != OWNER_UID:
        raise ValueError("Codex cache cleanup must run as the workspace owner")
    roots = {Path("/home/gts/.codex/.tmp"), Path("/home/gts/.codex/cache")}
    removed = []
    for target in CODEX_CACHE_TARGETS:
        if target.parent not in roots or target.is_symlink():
            raise ValueError("unexpected Codex cache target: " + str(target))
        if target.exists():
            if not target.is_dir():
                raise ValueError("Codex cache target is not a directory: " + str(target))
            shutil.rmtree(str(target))
            removed.append(str(target))
    sha = Path("/home/gts/.codex/.tmp/plugins.sha")
    if sha.exists():
        if sha.is_symlink() or not sha.is_file():
            raise ValueError("unexpected Codex cache marker")
        sha.unlink()
        removed.append(str(sha))
    print(json.dumps({"codex_regenerable_cache_removed": removed,
                      "preserved": ["sessions", "auth.json", "config.toml", "skills",
                                    "plugins/cache", "active sqlite databases"]},
                     ensure_ascii=False), flush=True)


def execute():
    if os.geteuid() != OWNER_UID:
        raise ValueError("storage recovery must be started by the workspace owner")
    prepare()
    expected_digest = digest_file(PLAN)
    subprocess.run(["/usr/bin/pkexec", "/usr/bin/python3", "-I", "-B",
                    str(Path(__file__).resolve()), "privileged", expected_digest], check=True)
    cleanup_codex_cache()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("prepare", "execute", "privileged"))
    parser.add_argument("plan_digest", nargs="?")
    args = parser.parse_args()
    if args.operation in ("prepare", "execute"):
        if args.plan_digest is not None:
            parser.error(args.operation + " takes no digest")
        prepare() if args.operation == "prepare" else execute()
    else:
        if not args.plan_digest:
            parser.error("privileged requires the prepared plan digest")
        privileged(args.plan_digest)


if __name__ == "__main__":
    main()
