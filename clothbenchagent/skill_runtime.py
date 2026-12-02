"""Versioned, data-only Scene Mapping Skill shared by prompts and routing.

No solver execution, skill installation, network calls or dynamic code loading.
Byte identities support replay/audit; they are not a sandbox or proof of use.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

import yaml

from .contracts.scene_package import digest


SKILL_ROOT = Path(__file__).resolve().parent / "skills" / "scene-mapping"
_IDENTITY_KEYS = ("name", "version", "bundle_digest", "procedure_registry_digest", "file_hashes")


def validate_skill_mode(mode):
    if not isinstance(mode, str) or mode not in ("on", "off"):
        raise ValueError("skill_mode must be exactly 'on' or 'off'")
    return mode


def skill_treatment(mode):
    """Run-owned intervention identity; off never reads the Skill bundle."""
    validate_skill_mode(mode)
    return {"protocol_version": "scene-mapping-ablation-v1", "skill_mode": mode,
            "scope": "skill_instructions_resources_and_procedure_routing",
            "scene_mapping_skill": skill_identity() if mode == "on" else None,
            "external_skill_access": "not_isolated_by_this_switch"}


def _resource_path(root, name):
    if not isinstance(name, str) or not name or "\\" in name:
        raise ValueError("invalid Skill resource name")
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts or str(relative) != name:
        raise ValueError("Skill resource must be a normalized relative path")
    path = root.joinpath(*relative.parts)
    if any(p.is_symlink() for p in (path,) + tuple(path.parents) if p != root and root in p.parents):
        raise ValueError("Skill resource symlinks are not allowed")
    if not path.is_file():
        raise ValueError("missing Skill resource: " + name)
    return path


def load_skill_bundle(root=None):
    """Read a fresh, coherent snapshot. Never cache stale procedure definitions."""
    root = Path(root if root is not None else SKILL_ROOT).resolve()
    manifest_bytes = _resource_path(root, "skill.json").read_bytes()
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    if (not isinstance(manifest, dict) or manifest.get("schema_version") != "scene-mapping-bundle-v1" or
            manifest.get("name") != "scene-mapping" or
            manifest.get("entrypoint") != "SKILL.md" or
            manifest.get("procedure_registry") != "procedures.json" or
            not isinstance(manifest.get("version"), str) or not manifest["version"]):
        raise ValueError("unsupported Skill bundle manifest")
    names = manifest.get("resources")
    if (not isinstance(names, list) or not all(isinstance(n, str) for n in names) or
            len(set(names)) != len(names) or "skill.json" in names or
            not {"SKILL.md", "procedures.json", "agents/openai.yaml"}.issubset(names)):
        raise ValueError("Skill manifest must list unique resources and required entrypoints")
    payloads = {"skill.json": manifest_bytes}
    payloads.update({name: _resource_path(root, name).read_bytes() for name in names})
    # Unlisted files would otherwise escape identity checks or leak into exports.
    actual = {str(p.relative_to(root).as_posix()) for p in root.rglob("*") if p.is_file() or p.is_symlink()}
    if actual != set(payloads):
        raise ValueError("unlisted or missing files in Skill bundle")
    texts = {name: value.decode("utf-8") for name, value in payloads.items()}
    match = re.match(r"\A---\n(.*?)\n---(?:\n|$)", texts["SKILL.md"], re.DOTALL)
    frontmatter = yaml.safe_load(match.group(1)) if match else None
    if (not isinstance(frontmatter, dict) or frontmatter.get("name") != manifest["name"] or
            not isinstance(frontmatter.get("metadata"), dict) or
            frontmatter.get("metadata", {}).get("version") != manifest["version"] or
            not frontmatter.get("description")):
        raise ValueError("Skill frontmatter and manifest disagree")
    registry = json.loads(texts["procedures.json"])
    if (not isinstance(registry, dict) or registry.get("schema_version") != "scene-mapping-procedures-v1" or
            not isinstance(registry.get("procedures"), list) or not registry["procedures"]):
        raise ValueError("invalid Skill procedure registry")
    ids = set()
    for procedure in registry["procedures"]:
        if not isinstance(procedure, dict):
            raise ValueError("procedure must be an object")
        pid = procedure.get("procedure_id")
        if not isinstance(pid, str) or not pid or pid in ids or not isinstance(procedure.get("version"), str) or not procedure["version"]:
            raise ValueError("procedures require unique IDs and versions")
        ids.add(pid)
        if procedure.get("reference") not in names or not procedure["reference"].endswith(".md"):
            raise ValueError("procedure reference not packaged")
        for field in ("families", "representations", "required_capabilities", "evidence_kinds",
                      "investigation", "allowed_operations", "forbidden", "revalidate", "initial_steps", "stages"):
            values = procedure.get(field)
            if not isinstance(values, list) or not values or not all(isinstance(v, str) and v for v in values):
                raise ValueError("procedure needs nonempty string list: " + field)
        if procedure["allowed_operations"] != ["json_field_replace"]:
            raise ValueError("Skill cannot expand the implemented patch operation boundary")
        if (procedure.get("program_group") not in ("SK-A", "SK-B", "SK-C") or
                not set(procedure["stages"]).issubset({"loaded", "probe", "formal"}) or
                not isinstance(procedure.get("repository_versions"), list) or
                procedure.get("knowledge_scope") not in ("generic_mechanism", "reviewed_development_evidence")):
            raise ValueError("invalid procedure scope/stage/version filter")
        if procedure.get("validation_level") != "source_derived_not_solver_validated":
            raise ValueError("unreviewed Skill procedure validation claim")
    hashes = {name: hashlib.sha256(value).hexdigest() for name, value in payloads.items()}
    return dict(name=manifest["name"], version=manifest["version"], file_hashes=hashes,
                bundle_digest=digest(hashes), procedure_registry_digest=hashes["procedures.json"],
                resource_texts=texts, procedures=registry["procedures"])


def skill_identity(bundle=None):
    bundle = load_skill_bundle() if bundle is None else bundle
    return {key: bundle[key] for key in _IDENTITY_KEYS}


def load_procedures():
    return load_skill_bundle()["procedures"]


def build_skill_context(task_type, selections=None):
    """Inject the real entrypoint and relevant references, not a name-only hint."""
    if task_type not in ("initial_scene_mapping", "diagnostic_scene_repair", "legacy_scene_preparation"):
        raise ValueError("unsupported Skill context task type")
    bundle = load_skill_bundle()
    selected = ["SKILL.md", "references/common-checks.md", "references/observations-and-handoff.md"]
    if task_type != "legacy_scene_preparation":
        selected.append("references/framework-handoff.md")
    if task_type == "diagnostic_scene_repair":
        selected.append("references/diagnosis.md")
        known = {p["procedure_id"]: p for p in bundle["procedures"]}
        requested = [p for selection in selections or [] for p in selection.get("eligible", [])]
        for procedure in requested:
            if procedure.get("procedure_id") not in known or procedure != known[procedure["procedure_id"]]:
                raise ValueError("selected procedure differs from the packaged Skill registry")
        for pid in sorted({p["procedure_id"] for p in requested}):
            selected.append(known[pid]["reference"])
    else:
        selected.append("references/repository-discovery.md")
        selected.append("references/material-selection.md")
    context = skill_identity(bundle)
    context.update(loaded_resource_paths=selected,
                   resources={name: bundle["resource_texts"][name] for name in selected},
                   procedure_validation_level="source_derived_not_solver_validated",
                   delivery_status="context_supplied_not_proof_of_model_use",
                   resource_access="Other resources are in the exported bundle; subprocesses use CBA_SKILL_DIR.")
    context["initial_programs"] = ([{k:p[k] for k in ("program_group", "procedure_id", "version", "initial_steps", "forbidden", "revalidate")}
                                    for p in bundle["procedures"]] if task_type != "diagnostic_scene_repair" else [])
    context["memory_policy"] = "frozen during evaluation; no online writeback or cross-test answer cache"
    return context


def export_skill(output, expected_digest=None):
    """Export a self-contained snapshot; refuse any overwrite or redirected path."""
    bundle = load_skill_bundle()
    if expected_digest is not None and bundle["bundle_digest"] != expected_digest:
        raise ValueError("Skill changed since context preparation")
    target = Path(output).absolute()
    if any(p.is_symlink() for p in (target,) + tuple(target.parents)):
        raise ValueError("Skill export may not follow a destination symlink")
    if target.exists():
        if not target.is_dir() or skill_identity(load_skill_bundle(target)) != skill_identity(bundle):
            raise ValueError("Skill export destination contains different content; choose a new directory")
    else:
        target.mkdir(parents=True, exist_ok=False)
        for name, value in sorted(bundle["resource_texts"].items()):
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(value.encode("utf-8"))
    return dict(skill_identity(bundle), output=str(target))
