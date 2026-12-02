from pathlib import Path

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None


def _norm(value):
    return str(value or "").strip().lower()


def _candidate_paths(root):
    root = Path(root)
    return [
        root / "evaluation_truth" / "reference_registry.yaml",
        root / "reference_registry.yaml",
        root / "evaluation" / "reference_registry.yaml",
    ]


def load_reference_registry(root):
    for path in _candidate_paths(root):
        if not path.exists():
            continue
        if yaml is None:
            return []
        try:
            with path.open("r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
        except Exception:
            return []
        refs = data.get("references", []) if isinstance(data, dict) else []
        out = []
        for row in refs:
            if isinstance(row, dict):
                current = dict(row)
                current["_registry_path"] = path
                out.append(current)
        return out
    return []


def find_reference_for_case(root, solver, case_slug, combo_id):
    refs = load_reference_registry(root)
    for row in refs:
        if _norm(row.get("solver")) == _norm(solver) and _norm(row.get("case_slug")) == _norm(case_slug):
            row_combo = _norm(row.get("combo_id") or "case_level")
            if row_combo in {_norm(combo_id), "case_level", "all"}:
                return row
    return None
