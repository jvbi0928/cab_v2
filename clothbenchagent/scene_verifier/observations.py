"""Explicit raw-artifact adapters, never recursive mixtures of old attempts.

The manifest is produced by the execution owner after process completion. This
module checks its bytes and bindings; it cannot authenticate a same-UID agent.
"""
import csv
import json
import math
from pathlib import Path

from ..contracts.scene_package import approved_file, convert, digest, file_digest, number


KINDS = {"object_state", "position", "bounds", "constraint", "constraint_dofs", "mesh_topology", "vertex_positions", "contact", "metric", "effective_parameter", "effective_vector", "execution_state", "numerical_state"}


def _numeric_state_csv_rows(path, source):
    """Recognize source-audited native nonfinite tokens, never a parser fallback.

    This separate opt-in profile does not reinterpret legacy CSV parse errors.
    It measures only the declared numeric fields of each object sample, not
    the whole solver memory. The owner must bind the profile to an exporter.
    """
    if not source.get("numeric_encoding_source_ref"):
        raise ValueError("native numeric encoding source required")
    tokens = source.get("native_nonfinite_tokens")
    if (not isinstance(tokens, list) or not tokens or len(set(tokens)) != len(tokens) or
            any(token not in ("nan", "NaN", "NAN", "inf", "-inf", "+inf", "Infinity", "-Infinity", "+Infinity") for token in tokens)):
        raise ValueError("explicit audited native nonfinite tokens required")
    columns = source["columns"]
    numeric = columns["values"]
    if (not isinstance(numeric, list) or not numeric or any(not isinstance(k, str) or not k for k in numeric)
            or len(set(numeric)) != len(numeric)):
        raise ValueError("distinct numeric field columns required")
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        header = reader.fieldnames
        expected = set(numeric + [columns["time"], columns["subject"]])
        if not header or len(set(header)) != len(header) or set(header) != expected:
            raise ValueError("numeric-state CSV header mismatch/duplicate")
        for line, raw in enumerate(reader, 2):
            if None in raw or any(value is None for value in raw.values()):
                raise ValueError("damaged numeric-state CSV row")
            nonfinite = []
            for key in numeric:
                token = raw[key].strip()
                if token in tokens:
                    nonfinite.append({"field": key, "native_token": token})
                elif not math.isfinite(float(token)):
                    # Includes overflow and undeclared encodings. No inferred
                    # physical failure from failed conversion or overflow.
                    raise ValueError("undeclared/nonfinite numeric conversion")
            yield {"kind": "numerical_state", "subjects": [raw[columns["subject"]]],
                   "time": number(float(raw[columns["time"]])), "time_unit": source["time_unit"],
                   "unit": "1", "basis": "source_audited_numeric_export",
                   "value": {"finite": not nonfinite, "fields": numeric, "nonfinite": nonfinite}}, "line:{}".format(line)


def _json_rows(path, source):
    data = json.loads(path.read_text(encoding="utf-8"))
    key = source.get("records_key", "observations")
    rows = data[key] if key else data
    if not isinstance(rows, list):
        raise ValueError("raw record array required")
    for i, row in enumerate(rows):
        yield row, "/{}/{}".format(key, i) if key else "/{}".format(i)


def _csv_rows(path, source):
    # Column correspondence is an approved adapter definition, not fuzzy matching.
    columns = source["columns"]
    with path.open("r", encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        for line, raw in enumerate(reader, 2):
            row = {"kind": source["kind"], "unit": source["unit"],
                   "time": float(raw[columns["time"]]), "time_unit": source["time_unit"],
                   "subjects": [raw[col] for col in columns["subjects"]]}
            if isinstance(columns["value"], list):
                row["value"] = [float(raw[col]) for col in columns["value"]]
            else:
                row["value"] = float(raw[columns["value"]])
            for key in ("center_definition", "basis", "metric"):
                if key in source:
                    row[key] = source[key]
            yield row, "line:{}".format(line)


def _inventory_rows(path, source):
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("complete") is not True:
        raise ValueError("complete runtime inventory flag required for absence conclusions")
    objects = data["objects"]
    ids = [obj["object_id"] for obj in objects]
    if len(ids) != len(set(ids)):
        raise ValueError("ambiguous duplicate runtime object IDs")
    common = {"kind": "object_state", "time": data["time"], "time_unit": data["time_unit"], "unit": "1"}
    for i, obj in enumerate(objects):
        yield dict(common, subjects=[obj["object_id"]], value={"present": True, "mode": obj["mode"],
                   "representation": obj["representation"]}), "/objects/{}".format(i)
    for missing in set(source["expected_subjects"]) - set(ids):
        yield dict(common, subjects=[missing], value={"present": False, "mode": None, "representation": None}), "/objects (absent from complete inventory)"


def _cipc_frames(path, source):
    """Yield each validated frame atomically, including the last complete frame
    before a truncated JSONL tail. Callers must report the later parse error;
    this is not permission to accept incomplete planned observation windows.
    """
    from ..native_cipc import snapshot_rows, validate_snapshot_clock
    from ..contracts.strict_io import loads
    # Vector-valued effective parameters use native axis names. Until a
    # complete vector/clock remapper is audited, disallow partial remapping.
    if source.get("coordinate_transform") or source.get("time_mapping"):
        raise ValueError("native adapter requires the task's native world-meter/second frame; partial remapping is unsupported")
    with path.open(encoding="utf-8") as stream:
        previous, sequence, identity = None, 0, None
        initial_native_input=None;native_port=None
        for line, text in enumerate(stream, 1):
            data = loads(text)
            if data.get("schema_version") != "cipc-native-v1" or data.get("run_id") != source["run_id"]:
                raise ValueError("native snapshot version/execution identity mismatch")
            if data.get("length_unit") != "m" or data.get("coordinate_space") != "world":
                raise ValueError("native snapshot requires audited world-meter coordinates")
            sequence = validate_snapshot_clock(data["native_snapshot"]["step"], data["time"], previous, sequence)
            previous = data["time"]
            current_identity = digest({"components": data["components"], "center_definition": data["center_definition"]})
            if identity is not None and current_identity != identity:
                raise ValueError("native component identity or center definition changed within an execution")
            identity = current_identity
            port=data['settings'].get('effective_port')
            if line==1:native_port=port
            elif port!=native_port:raise ValueError('native observation port changed within execution')
            if port and port.get('port_id')=='cipc-ie-fresh-shell-state-v1':
                raw=data['native_snapshot']['integration_input']
                if line==1:initial_native_input=raw
                elif sequence==1 and raw!=initial_native_input:
                    raise ValueError('first native step differs from recorded complete initial input')
            rows = snapshot_rows(data["native_snapshot"], data["components"], data["time"], data["settings"], data["center_definition"])
            actual = {r["subjects"][0] for r in rows if r["kind"] == "object_state"}
            for missing in set(source["expected_subjects"]) - actual:
                rows.append({"kind": "object_state", "subjects": [missing], "time": data["time"], "time_unit": "s", "unit": "1",
                             "value": {"present": False, "mode": None, "representation": None}})
            yield rows, "line:{} (derived from native snapshot)".format(line)


def _cipc_rows(path, source):
    for rows, locator in _cipc_frames(path, source):
        for row in rows:
            yield row, locator


def _obj_rows(path, source):
    # Reuse existing geometry computation, with strict front validation (legacy
    # reader tolerates damaged vertices, which is unsuitable for acceptance).
    from ..scene_integrity import _obj_vertices, _bbox_from_vertices
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("v "):
            parts = line.split()
            if len(parts) != 4 or not all(math.isfinite(float(v)) for v in parts[1:]):
                raise ValueError("malformed/nonfinite OBJ vertex")
    vertices = _obj_vertices(path)
    if not vertices:
        raise ValueError("OBJ has no vertices")
    # Only actual world-space exports. An input asset is not a loaded object.
    if source.get("coordinate_space") != "world" or not source.get("runtime_binding_ref"):
        raise ValueError("world-space export and actual runtime binding required")
    indices = source.get("vertex_indices")
    if indices is not None:
        if not indices or len(indices) != len(set(indices)) or any(type(i) is not int or i < 0 or i >= len(vertices) for i in indices):
            raise ValueError("invalid component vertex indices")
        vertices = [vertices[i] for i in indices]
    bbox = _bbox_from_vertices(vertices)
    common = {"subjects": source["subjects"], "time": source["time"], "time_unit": source["time_unit"], "unit": source["unit"]}
    bounds = {"min": [bbox["min_" + k] for k in "xyz"], "max": [bbox["max_" + k] for k in "xyz"]}
    yield dict(common, kind="bounds", value=bounds), "vertices:" + str(indices if indices is not None else "all")
    center = source["center_definition"]
    if center == "bbox_center":
        value = [(bounds["min"][i] + bounds["max"][i]) / 2 for i in range(3)]
    elif center == "centroid":
        value = [sum(v[i] for v in vertices) / len(vertices) for i in range(3)]
    else:
        raise ValueError("OBJ alone cannot supply requested center definition")
    yield dict(common, kind="position", value=value, center_definition=center), "vertices:" + str(indices if indices is not None else "all")


from ..native_stiffgipc import observation_rows as _stiffgipc_rows

ADAPTERS = {"runtime-json-v1": _json_rows, "runtime-csv-v1": _csv_rows, "world-obj-v1": _obj_rows,
            "stiffgipc-device-jsonl-v1": _stiffgipc_rows,
            "runtime-inventory-json-v1": _inventory_rows, "cipc-native-jsonl-v1": _cipc_rows,
            "runtime-numeric-state-csv-v1": _numeric_state_csv_rows}


def _normalize_coordinates(row, source):
    derivation = []
    clock = source.get("time_mapping")
    if clock:
        if not clock.get("source_ref") or number(clock["scale_seconds"]) <= 0:
            raise ValueError("frame/step clock mapping needs positive scale and source")
        row["time"] = number(row["time"]) * clock["scale_seconds"] + number(clock["offset_seconds"])
        row["time_unit"] = "s"
        derivation.append({"time_mapping": clock})
    transform = source.get("coordinate_transform")
    if transform and row["kind"] in ("position", "bounds", "vertex_positions"):
        if not transform.get("source_ref"):
            raise ValueError("coordinate conversion source required")
        matrix = transform["basis"]
        if len(matrix) != 3 or any(len(v) != 3 for v in matrix):
            raise ValueError("3x3 coordinate basis required")
        for vector in matrix:
            for value in vector:
                number(value)
        if any(abs(sum(matrix[k][i] * matrix[k][j] for k in range(3)) - (1 if i == j else 0)) > 1e-10
               for i in range(3) for j in range(3)):
            raise ValueError("coordinate basis must be orthonormal; use unit conversion for scale")
        target = transform["unit"]
        translation = transform["translation"]
        if len(translation) != 3:
            raise ValueError("three world translation coordinates required")
        def vector(value):
            if len(value) != 3:
                raise ValueError("three-component vector required")
            native = [convert(v, row["unit"], target) for v in value]
            return [sum(matrix[i][j] * native[j] for j in range(3)) + number(translation[i]) for i in range(3)]
        if row["kind"] == "position":
            if row.get("center_definition") == "bbox_center" and not all(sum(abs(v) > 1e-10 for v in axis) == 1 for axis in matrix):
                raise ValueError("arbitrary rotated bbox center requires geometry re-extraction, not a center shortcut")
            row["value"] = vector(row["value"])
        elif row["kind"] == "vertex_positions":
            row["value"] = {key: vector(value) for key, value in row["value"].items()}
        else:
            if not all(sum(abs(v) > 1e-10 for v in axis) == 1 for axis in matrix):
                raise ValueError("bounds conversion only supports signed axis permutations; re-extract actual geometry for rotations")
            lo, hi = row["value"]["min"], row["value"]["max"]
            corners = [vector([x, y, z]) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
            row["value"] = {"min": [min(v[i] for v in corners) for i in range(3)], "max": [max(v[i] for v in corners) for i in range(3)]}
        if "error_bound" in row:
            row["error_bound"] = convert(row["error_bound"], row["unit"], target)
        row["unit"] = target
        derivation.append({"coordinate_transform": transform})
    return derivation


def _validate_row(row):
    if row.get("kind") not in KINDS:
        raise ValueError("unsupported observation kind")
    if not isinstance(row.get("subjects"), list) or not row["subjects"] or any(not isinstance(s, str) or not s for s in row["subjects"]):
        raise ValueError("explicit runtime subject IDs required")
    if row["kind"] == "contact":
        if len(row["subjects"]) != 2 or row["subjects"][0] == row["subjects"][1]:
            raise ValueError("native contact requires a distinct target pair, not global count")
        row["subjects"] = sorted(row["subjects"])
    elif len(row["subjects"]) != 1:
        raise ValueError("non-contact record requires one runtime object")
    row["time"] = convert(row["time"], row.pop("time_unit"), "s")
    if row["time"] < 0:
        raise ValueError("negative simulation time")
    if "unit" not in row or "value" not in row:
        raise ValueError("unit and measured value required")
    def finite(value):
        if isinstance(value, float):
            number(value)
        elif isinstance(value, dict):
            for val in value.values():
                finite(val)
        elif isinstance(value, list):
            for val in value:
                finite(val)
    finite(row["value"])
    if row['kind']=='effective_parameter':
        from ..contracts.scalar_samples import scalar_bounds
        scalar_bounds(row['value'])
    if row["kind"] in ("contact", "metric"):
        number(row["value"])
    if row["kind"] == "contact" and row["value"] < 0:
        raise ValueError("negative contact metric is not absence evidence")
    return row


def extract_observations(instance, mapping, execution, output_dir, sources):
    """Missing files -> UNAVAILABLE downstream; corruption -> explicit ERROR."""
    bundle = {"instance_digest": instance["instance_digest"], "candidate_digest": mapping["candidate_digest"],
              "combo_id": mapping["combo_id"], "mapping_digest": digest(mapping),
              "adapter_version": "1.0", "run_id": execution["run_id"],
              "observations": [], "errors": [], "missing_artifacts": []}
    for key in ("instance_digest", "candidate_digest", "combo_id", "mapping_digest"):
        if execution.get(key) != bundle[key]:
            bundle["errors"].append({"reason": "execution manifest binding mismatch: " + key})
            return bundle
    artifacts = execution.get("artifacts", {})
    for source in sources:
        relative = source["path"]
        try:
            if source.get("origin") != "runtime_export":
                raise ValueError("configuration and agent declarations are not runtime observations")
            if relative not in artifacts:
                bundle["missing_artifacts"].append(relative)
                continue
            path = approved_file(output_dir, relative)
            if file_digest(path) != artifacts[relative]["sha256"]:
                raise ValueError("raw artifact changed after execution")
            adapter = ADAPTERS.get(source["adapter_id"])
            if adapter is None:
                raise ValueError("unregistered observation adapter")
            effective_source = source
            if source["adapter_id"] in ("runtime-inventory-json-v1", "cipc-native-jsonl-v1", "stiffgipc-device-jsonl-v1"):
                effective_source = dict(source, run_id=execution["run_id"], expected_subjects=[oid for binding in mapping["roles"].values() for oid in binding["object_ids"]])
            for raw, locator in adapter(path, effective_source):
                if not isinstance(raw, dict):
                    raise ValueError("each observation must be an object")
                # Never accept supplied status, provenance or claimed raw_refs.
                row = {k: v for k, v in raw.items() if k in ("kind", "subjects", "time", "time_unit", "unit", "value",
                       "metric", "basis", "center_definition", "error_bound", "error_source_ref", "component_complete",
                       "vertex_identity", "identity_source_ref")}
                if source['adapter_id'] == 'cipc-native-jsonl-v1':
                    # These are rederived by the audited native reader, not
                    # copied from a candidate's cached observation claims.
                    for key in ('coordinate_space', 'state_epoch', 'scene_inventory'):
                        if key in raw:
                            row[key] = raw[key]
                if source["adapter_id"] not in ("cipc-native-jsonl-v1", "stiffgipc-device-jsonl-v1"):
                    # Identity guarantees belong to the source-audited adapter,
                    # never to a claim written into candidate runtime JSON.
                    row.pop("vertex_identity", None)
                    row.pop("identity_source_ref", None)
                    if row["kind"] == "vertex_positions" and source.get("vertex_identity_source_ref"):
                        if source.get("vertex_identity") != "stable_material_vertex_ids":
                            raise ValueError("unregistered vertex identity policy")
                        row.update(vertex_identity=source["vertex_identity"], identity_source_ref=source["vertex_identity_source_ref"])
                normalization = _normalize_coordinates(row, source)
                source_clock_unit = row["time_unit"]
                row = _validate_row(row)
                row["normalization"] = normalization + [{"time_unit_conversion": [source_clock_unit, "s"]}]
                row["source_stage"] = execution["stage"]
                row["raw_refs"] = [{"run_id": execution["run_id"], "path": relative,
                                    "sha256": artifacts[relative]["sha256"], "locator": locator,
                                    "adapter_id": source["adapter_id"], "source_definition_digest": digest(source)}]
                row["observation_id"] = digest(row)
                bundle["observations"].append(row)
        except (ValueError, TypeError, KeyError, OSError, IndexError) as exc:
            bundle["errors"].append({"path": relative, "reason": "{}: {}".format(type(exc).__name__, exc),
                                     "check_ids": source.get("check_ids", [])})
    return bundle
