#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import py_compile
import re
import shutil
import stat
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTENSIONS = os.path.join(ROOT, "extensions")
SDK = os.path.join(ROOT, "sdk", "python", "zestbay_ext.py")
INDEX = os.path.join(ROOT, "index.json")
REPO = "lemonxah/zestbay-extensions"
PROTOCOL = 1
PERMISSIONS = {"control"}
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
PART_RE = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]*$")
VERSION_RE = re.compile(r"^\d+(\.\d+){0,3}([-+][0-9A-Za-z.-]+)?$")
TAG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")
PROGRAM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
SKIP_DIRS = {"__pycache__"}
SKIP_SUFFIXES = (".pyc", ".pyo")
FILE_LIMIT = 8 << 20
TOTAL_LIMIT = 32 << 20
MAX_FILES = 200
MAX_DEPTH = 6


def version_key(v):
    out = []
    for part in re.split(r"[.\-+]", v.lstrip("v")):
        out.append((int(part), "") if part.isdigit() else (0, part))
    while out and out[-1] == (0, ""):
        out.pop()
    return out


def newer(a, b):
    return version_key(a) > version_key(b)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def list_files(folder, errors, ext_id):
    files = []
    total = 0
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for d in dirnames:
            full = os.path.join(dirpath, d)
            if os.path.islink(full):
                errors.append("{}: {} is a symlink".format(ext_id, os.path.relpath(full, folder)))
        for name in sorted(filenames):
            if name.endswith(SKIP_SUFFIXES):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, folder).replace(os.sep, "/")
            parts = rel.split("/")
            if os.path.islink(full):
                errors.append("{}: {} is a symlink".format(ext_id, rel))
                continue
            if len(parts) > MAX_DEPTH or len(rel) > 200 or not all(PART_RE.match(p) for p in parts):
                errors.append("{}: {} has an unsafe name (letters, digits, . _ - only, no hidden files)".format(ext_id, rel))
                continue
            st = os.stat(full)
            if st.st_size > FILE_LIMIT:
                errors.append("{}: {} is larger than 8 MB".format(ext_id, rel))
                continue
            total += st.st_size
            entry = {"path": rel, "sha256": sha256(full), "size": st.st_size}
            if st.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH) and not rel.endswith(".py"):
                entry["exec"] = True
            files.append(entry)
    if len(files) > MAX_FILES:
        errors.append("{}: more than {} files".format(ext_id, MAX_FILES))
    if total > TOTAL_LIMIT:
        errors.append("{}: larger than 32 MB in all".format(ext_id))
    files.sort(key=lambda f: f["path"])
    return files


def string(m, key, errors, ext_id, required=True, limit=300):
    v = m.get(key, "")
    if not isinstance(v, str):
        errors.append("{}: {} must be text".format(ext_id, key))
        return ""
    v = v.strip()
    if required and not v:
        errors.append("{}: {} is missing".format(ext_id, key))
    if len(v) > limit:
        errors.append("{}: {} is longer than {} characters".format(ext_id, key, limit))
    return v


def check_extension(ext_id, folder, errors):
    if not ID_RE.match(ext_id):
        errors.append("{}: the folder name is the id: letters, digits, . _ - only, up to 64".format(ext_id))
        return None
    path = os.path.join(folder, "extension.json")
    try:
        with open(path) as f:
            m = json.load(f)
    except FileNotFoundError:
        errors.append("{}: extension.json is missing".format(ext_id))
        return None
    except ValueError as e:
        errors.append("{}: extension.json is not valid JSON: {}".format(ext_id, e))
        return None
    if not isinstance(m, dict):
        errors.append("{}: extension.json must be an object".format(ext_id))
        return None
    before = len(errors)
    name = string(m, "name", errors, ext_id, limit=60)
    description = string(m, "description", errors, ext_id, limit=300)
    version = string(m, "version", errors, ext_id, limit=32)
    if version and not VERSION_RE.match(version):
        errors.append("{}: version {!r} should look like 1.2.3".format(ext_id, version))
    author = string(m, "author", errors, ext_id, limit=80)
    license_ = string(m, "license", errors, ext_id, limit=40)
    homepage = string(m, "homepage", errors, ext_id, required=False, limit=300)
    if homepage and not homepage.startswith("https://"):
        errors.append("{}: homepage must be an https:// address".format(ext_id))
    if not homepage:
        homepage = "https://github.com/{}/tree/main/extensions/{}".format(REPO, ext_id)
    protocol = m.get("protocol", 1)
    if not isinstance(protocol, int) or protocol < 1 or protocol > PROTOCOL:
        errors.append("{}: protocol must be 1..{}".format(ext_id, PROTOCOL))
    permissions = m.get("permissions", [])
    if not isinstance(permissions, list) or not set(permissions) <= PERMISSIONS:
        errors.append("{}: permissions can only hold {}".format(ext_id, sorted(PERMISSIONS)))
        permissions = []
    requires = m.get("requires", [])
    if not isinstance(requires, list) or not all(isinstance(r, str) and PROGRAM_RE.match(r) for r in requires):
        errors.append("{}: requires must be a list of program names".format(ext_id))
        requires = []
    tags = m.get("tags", [])
    if not isinstance(tags, list) or len(tags) > 8 or not all(isinstance(t, str) and TAG_RE.match(t) for t in tags):
        errors.append("{}: tags must be up to 8 lowercase words".format(ext_id))
        tags = []
    command = m.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(c, str) and c for c in command):
        errors.append("{}: command must be a non-empty list of text".format(ext_id))
    else:
        program = command[0]
        if "/" in program:
            target = os.path.normpath(os.path.join(folder, program))
            if not target.startswith(folder + os.sep) or not os.path.isfile(target):
                errors.append("{}: command {} is not a file in the extension".format(ext_id, program))
            elif not os.access(target, os.X_OK):
                errors.append("{}: {} must be executable (chmod +x)".format(ext_id, program))
        elif program not in requires:
            errors.append("{}: add {!r} to requires, so people are told when they don't have it".format(ext_id, program))
    files = list_files(folder, errors, ext_id)
    for f in files:
        if f["path"].endswith(".py"):
            target = os.path.join(folder, f["path"])
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    py_compile.compile(target, cfile=os.path.join(tmp, "x.pyc"), doraise=True)
                except py_compile.PyCompileError as e:
                    errors.append("{}: {} does not compile: {}".format(ext_id, f["path"], e.msg.strip()))
        if os.path.basename(f["path"]) == "zestbay_ext.py" and f["sha256"] != sha256(SDK):
            errors.append("{}: {} differs from sdk/python/zestbay_ext.py; run tools/build_index.py sync".format(ext_id, f["path"]))
    if len(errors) > before:
        return None
    return {
        "id": ext_id,
        "name": name,
        "description": description,
        "version": version,
        "author": author,
        "license": license_,
        "homepage": homepage,
        "protocol": protocol,
        "permissions": sorted(permissions),
        "requires": requires,
        "tags": tags,
        "files": files,
    }


def load_index(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return {e["id"]: e for e in data.get("extensions", [])}, data.get("base", "")
    except (OSError, ValueError, KeyError):
        return {}, ""


def collect(errors):
    entries = []
    if not os.path.isdir(EXTENSIONS):
        return entries
    for ext_id in sorted(os.listdir(EXTENSIONS)):
        folder = os.path.join(EXTENSIONS, ext_id)
        if os.path.isdir(folder) and not ext_id.startswith("."):
            entry = check_extension(ext_id, folder, errors)
            if entry is not None:
                entries.append(entry)
    return entries


def compare(entries, previous, errors):
    for e in entries:
        old = previous.get(e["id"])
        if old is None:
            continue
        if old.get("files") != e["files"] and not newer(e["version"], old.get("version", "")):
            errors.append("{}: files changed, so raise its version above {}".format(e["id"], old.get("version", "")))
        elif newer(old.get("version", ""), e["version"]):
            errors.append("{}: version went down from {}".format(e["id"], old.get("version", "")))


def base_for(ref):
    return "https://raw.githubusercontent.com/{}/{}/extensions".format(REPO, ref)


def build(ref, previous, previous_base):
    errors = []
    entries = collect(errors)
    compare(entries, previous, errors)
    new_base = base_for(ref)
    for e in entries:
        old = previous.get(e["id"])
        unchanged = old is not None and old.get("files") == e["files"] and old.get("version") == e["version"]
        e["base"] = (old.get("base") or previous_base) if unchanged else new_base
    return {"format": 1, "base": new_base, "extensions": entries}, errors


def sync():
    changed = 0
    for dirpath, _, filenames in os.walk(ROOT):
        if ".git" in dirpath.split(os.sep):
            continue
        for name in filenames:
            full = os.path.join(dirpath, name)
            if name == "zestbay_ext.py" and full != SDK and sha256(full) != sha256(SDK):
                shutil.copyfile(SDK, full)
                print("updated", os.path.relpath(full, ROOT))
                changed += 1
    return changed


def main():
    parser = argparse.ArgumentParser(description="Check the extensions and write index.json")
    sub = parser.add_subparsers(dest="command", required=True)
    check_cmd = sub.add_parser("check", help="Check every extension; change nothing")
    check_cmd.add_argument("--previous", default=INDEX, help="the published index.json to compare versions with")
    build_cmd = sub.add_parser("build", help="Check, then write index.json")
    build_cmd.add_argument("--ref", required=True, help="the commit the files are downloaded from")
    build_cmd.add_argument("--previous", default=INDEX)
    build_cmd.add_argument("--out", default=INDEX)
    sub.add_parser("sync", help="Copy sdk/python/zestbay_ext.py into every extension that has one")
    args = parser.parse_args()

    if args.command == "sync":
        sync()
        return 0
    previous, previous_base = load_index(args.previous)
    ref = getattr(args, "ref", None) or "main"
    index, errors = build(ref, previous, previous_base)
    for e in errors:
        print("error:", e, file=sys.stderr)
    if errors:
        return 1
    if args.command == "check":
        print("{} extensions OK".format(len(index["extensions"])))
        return 0
    old = None
    try:
        with open(args.out) as f:
            old = json.load(f)
    except (OSError, ValueError):
        pass
    if old is not None and old.get("extensions") == index["extensions"]:
        print("index.json is up to date")
        return 0
    with open(args.out, "w") as f:
        json.dump(index, f, indent=2)
        f.write("\n")
    print("wrote {} with {} extensions".format(os.path.relpath(args.out, ROOT), len(index["extensions"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
