"""Bounded data-only interchange for the handoff-v1 path (no pickle/eval).

The canonical profile is Python JSON, sorted keys, UTF-8, finite IEEE numbers.
It is explicitly NOT advertised as RFC 8785 or a cross-language numeric codec.
Legacy content digests are left unchanged.
"""
import hashlib
import json
import math
from pathlib import Path, PurePosixPath

MAX_INTEGER = 2**53 - 1


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key: " + str(key))
        result[key] = value
    return result


def validate_data(value, depth=0):
    if depth > 64:
        raise ValueError("maximum nesting depth exceeded")
    if value is None or type(value) in (bool, str):
        return value
    if type(value) is int:
        if abs(value) > MAX_INTEGER:
            raise ValueError("integer outside exact interchange range")
    elif type(value) is float:
        if not math.isfinite(value):
            raise ValueError("nonfinite interchange number")
    elif isinstance(value, list):
        for item in value:
            validate_data(item, depth + 1)
    elif isinstance(value, dict):
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError("string mapping keys required")
            validate_data(item, depth + 1)
    else:
        raise ValueError("unsupported interchange value: " + type(value).__name__)
    return value


def loads(text, format="json"):
    if format == "json":
        value = json.loads(text, object_pairs_hook=unique_pairs)
    elif format in ("yaml", "yml"):
        import yaml
        class Loader(yaml.SafeLoader):
            pass
        def mapping(loader, node):
            # Merge keys are rejected rather than silently overriding originals.
            return unique_pairs((loader.construct_object(k, deep=True), loader.construct_object(v, deep=True))
                                for k, v in node.value)
        Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
        value = yaml.load(text, Loader=Loader)
    else:
        raise ValueError("unregistered interchange format")
    return validate_data(value)


def load(path, max_bytes=16 * 1024**2):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > max_bytes:
        raise ValueError("missing, redirected or oversized record")
    with path.open("rb") as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError("record grew beyond size limit")
    return loads(raw.decode("utf-8"), path.suffix.lstrip("."))


def canonical(value):
    validate_data(value)
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def content_hash(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def exact_fields(value, required, optional=(), context=None):
    if not isinstance(value, dict) or set(required) - set(value) or set(value) - set(required) - set(optional):
        actual=set(value) if isinstance(value,dict) else set()
        raise ValueError("missing or unknown fields; required=" + str(sorted(required))+
            '; missing='+str(sorted(set(required)-actual))+
            '; unexpected='+str(sorted(actual-set(required)-set(optional)))+
            ('; path='+context if context else '')+
            ('; expected object, got '+type(value).__name__ if not isinstance(value,dict) else ''))


def confined(root, relative, must_exist=True):
    root = Path(root).absolute()
    rel = PurePosixPath(relative)
    if (not relative or "\\" in relative or rel.is_absolute() or ".." in rel.parts
            or str(rel) != relative or relative == "."):
        raise ValueError("normalized relative path required")
    target = root.joinpath(*rel.parts)
    if any(p.is_symlink() for p in (target,) + tuple(target.parents)):
        raise ValueError("symlink in artifact path")
    target.resolve().relative_to(root.resolve())
    if must_exist and not target.is_file():
        raise ValueError("artifact is missing")
    return target
