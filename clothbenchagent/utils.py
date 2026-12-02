import csv
import json
import os
from pathlib import Path

LOCAL_PATH_TOKENS = ["/home/gts", "桌面", "下载", "初稿", ".docx"]
RISKY_OLD_DATA_PHRASES = [
    "reuse old data",
    "previous data",
    "old experiments",
    "post-process existing results",
]
AUTONOMY_OVERCLAIM_PHRASES = [
    "autonomous physical validation",
    "independently validates physical correctness",
    "automatically validates physical correctness",
    "autonomous scientific correctness",
]


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data):
    ensure_dir(path.parent)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def read_text(path: Path, default=""):
    if not path.exists():
        return default
    return path.read_text(encoding="utf-8")


def write_text(path: Path, text: str):
    ensure_dir(path.parent)
    path.write_text(text, encoding="utf-8")


def read_csv(path: Path):
    if not path.exists():
        return []
    # Detailed audit violations can exceed Python's small default CSV field
    # limit. Keep a bounded but practical ceiling for recovery reports.
    csv.field_size_limit(max(csv.field_size_limit(), 16 * 1024 * 1024))
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, fieldnames, rows):
    ensure_dir(path.parent)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def slugify(name: str) -> str:
    return (
        name.strip()
        .lower()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("/", "_")
    )


def yesno_to_score(value: str) -> float:
    return 1.0 if str(value).strip().lower() == "yes" else 0.0


def completeness_score(completeness: dict) -> str:
    keys = [
        "raw_data",
        "task_spec",
        "normalized_telemetry",
        "audit_report",
        "plot_source_csv",
        "keyframes",
        "human_review",
        "final_paper_table",
    ]
    score = sum(yesno_to_score(completeness.get(k, "no")) for k in keys) / float(len(keys))
    return "{:.3f}".format(score)


def _yaml_scalar(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def yaml_dump(data, indent=0):
    lines = []
    pad = "  " * indent
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, (dict, list)):
                lines.append(f"{pad}{key}:")
                lines.extend(yaml_dump(value, indent + 1))
            elif value is None:
                lines.append(f"{pad}{key}: unavailable")
            elif isinstance(value, str) and value == "":
                lines.append(f"{pad}{key}: unavailable")
            else:
                lines.append(f"{pad}{key}: {_yaml_scalar(value)}")
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, (dict, list)):
                lines.append(f"{pad}-")
                lines.extend(yaml_dump(item, indent + 1))
            else:
                lines.append(f"{pad}- {_yaml_scalar(item)}")
    return lines


def write_yaml(path: Path, data):
    ensure_dir(path.parent)
    path.write_text("\n".join(yaml_dump(data)) + "\n", encoding="utf-8")


def safe_source_label(text: str) -> str:
    if not text:
        return "unavailable"
    for bad in ["/home/", "桌面", "下载", ".docx", "初稿"]:
        if bad in text:
            return "requires source-label replacement"
    return text


def list_case_dirs(workspace: Path):
    cases_dir = workspace / "cases"
    if not cases_dir.exists():
        return []
    return sorted([p for p in cases_dir.iterdir() if p.is_dir()])


def copy_file(src: Path, dst: Path):
    ensure_dir(dst.parent)
    with src.open("rb") as fsrc, dst.open("wb") as fdst:
        fdst.write(fsrc.read())


def env_rel(path: Path, base: Path) -> str:
    try:
        return path.relative_to(base).as_posix()
    except Exception:
        return os.path.abspath(str(path))


def normalize_text_value(value):
    return str(value or "").strip().lower()


def is_unavailable(value):
    return normalize_text_value(value) in ("", "unavailable", "not recorded", "requires author verification", "unknown", "missing")


def find_text_hits(text: str, phrases):
    content = text or ""
    lowered = content.lower()
    return [p for p in phrases if p.lower() in lowered]


def find_non_negated_hits(text: str, phrases):
    content = text or ""
    lowered = content.lower()
    hits = []
    for phrase in phrases:
        needle = phrase.lower()
        start = 0
        matched = False
        while True:
            idx = lowered.find(needle, start)
            if idx < 0:
                break
            prefix = lowered[max(0, idx - 40):idx]
            negation_markers = [
                "does not",
                "do not",
                "must not",
                "not ",
                "no ",
                "rather than",
                "without claiming",
                "does not certify",
                "not as",
            ]
            if not any(marker in prefix for marker in negation_markers):
                matched = True
                break
            start = idx + len(needle)
        if matched:
            hits.append(phrase)
    return hits


def scan_file_for_phrases(path: Path, phrases):
    if not path.exists() or not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return []
    return find_text_hits(text, phrases)


def scan_tree_for_phrases(root: Path, phrases, suffixes=None):
    hits = []
    suffixes = suffixes or {".md", ".csv", ".yaml", ".json", ".mmd", ".txt"}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in suffixes:
            continue
        for hit in scan_file_for_phrases(path, phrases):
            hits.append((path, hit))
    return hits


def scan_tree_for_non_negated_phrases(root: Path, phrases, suffixes=None):
    hits = []
    suffixes = suffixes or {".md", ".csv", ".yaml", ".json", ".mmd", ".txt"}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in suffixes:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        for hit in find_non_negated_hits(text, phrases):
            hits.append((path, hit))
    return hits
