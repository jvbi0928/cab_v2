"""Public, solver-independent material decisions, separate from Skill treatment.

The owner freezes selections before construction. This verifies provenance and
literal config bindings, NOT physical suitability or that a model read a file.
"""
import json

from .contracts.scene_package import digest, file_digest, number
from .contracts.strict_io import exact_fields


def pointer_value(document, pointer):
    if not isinstance(pointer, str) or not pointer.startswith('/'):
        raise ValueError('material binding needs an absolute JSON pointer')
    value = document
    for part in pointer[1:].split('/'):
        key = part.replace('~1', '/').replace('~0', '~')
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def validate_material_review(review, dependencies, files):
    exact_fields(review, {'schema_version', 'profile_id', 'selected_by', 'parameters', 'validation'})
    if review['schema_version'] != 'material-selection-v1':
        raise ValueError('unsupported material selection record')
    if any(not isinstance(review[k], str) or not review[k].strip() for k in ('profile_id', 'selected_by')):
        raise ValueError('material profile and selection author required')
    validation = review['validation']
    exact_fields(validation, {'status', 'evidence_refs', 'limitations'})
    if (validation['status'] not in ('not_evaluated', 'development_compared') or
            not isinstance(validation['limitations'], list) or not validation['limitations'] or
            not all(isinstance(v,str) and v.strip() for v in validation['limitations'])):
        raise ValueError('explicit material validation status and limitations required')

    def references(refs, required):
        if not isinstance(refs, list) or (required and not refs):
            raise ValueError('material source/evidence references required')
        for ref in refs:
            exact_fields(ref, {'dependency_id', 'sha256', 'locator'})
            entry = dependencies.get(ref['dependency_id'])
            if (not entry or entry['category'] not in ('source', 'provenance', 'config') or
                    ref['sha256'] != entry['sha256'] or file_digest(entry['path']) != ref['sha256'] or
                    not isinstance(ref['locator'], str) or not ref['locator'].strip()):
                raise ValueError('material reference missing, changed or unlocated')
    references(validation['evidence_refs'], validation['status'] == 'development_compared')
    if not isinstance(review['parameters'], list) or not review['parameters']:
        raise ValueError('material parameters required')
    bindings = set()
    for p in review['parameters']:
        exact_fields(p, {'file_id', 'pointer', 'value', 'unit', 'meaning', 'selection_basis',
                         'source_refs', 'example_values', 'range_status', 'rationale'})
        if p['file_id'] not in files or files[p['file_id']]['category'] != 'config':
            raise ValueError('material binding must address an approved config')
        if not isinstance(p['pointer'], str) or not p['pointer'].startswith('/'):
            raise ValueError('material binding needs an absolute JSON pointer')
        key = (p['file_id'], p['pointer'])
        if key in bindings:
            raise ValueError('duplicate material binding')
        bindings.add(key)
        number(p['value'])
        if any(not isinstance(p[k], str) or not p[k].strip() for k in ('unit', 'meaning', 'rationale')):
            raise ValueError('material unit, meaning and rationale required')
        if p['selection_basis'] not in ('task_prescribed', 'source_informed'):
            raise ValueError('explicit prescribed/selected material authority required')
        if p['selection_basis'] == 'source_informed' and validation['status'] != 'development_compared':
            raise ValueError('selected material needs pre-freeze development evidence')
        if p['range_status'] not in ('example_values_not_validated_range', 'unknown'):
            raise ValueError('example values must not be advertised as a validated range')
        if not isinstance(p['example_values'], list):
            raise ValueError('material example values must be a list')
        for value in p['example_values']:
            number(value)
        references(p['source_refs'], True)
    return {'review_digest': digest(review), 'bound_parameters': len(bindings),
            'validation_status': validation['status'], 'physical_accuracy_certified': False}


def check_material_bindings(review, contents):
    """Reject changed frozen selections before publishing any candidate files."""
    documents = {}
    for p in review['parameters']:
        key = p['file_id']
        if key not in documents:
            documents[key] = json.loads(contents[key])
        try:
            actual = pointer_value(documents[key], p['pointer'])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ValueError('missing frozen material binding: '+p['pointer']) from exc
        number(actual)
        if actual != p['value']:
            raise ValueError('frozen material selection changed: '+p['pointer'])
