"""Solver-independent scalar semantics. A declaration never grants evidence trust.

Adapters translate units and declare meanings; the owner verifies their source /
binary binding separately. Missing measurements are not zero or nonconvergence.
"""
import math

STATUSES = ('measured', 'unavailable', 'not_applicable')
SEMANTIC_FIELDS = ('quantity', 'unit', 'norm', 'normalization', 'stage', 'scope', 'definition')


def validate_catalog(catalog):
    if not isinstance(catalog, dict) or len(catalog) > 64:
        raise ValueError('bounded metric catalog required')
    for name, item in catalog.items():
        if not isinstance(name, str) or not name or not isinstance(item, dict):
            raise ValueError('named metric descriptor required')
        for field in SEMANTIC_FIELDS + ('availability', 'value_type', 'source'):
            if not isinstance(item.get(field), str) or not item[field] or len(item[field]) > 2048:
                raise ValueError('missing or unbounded metric semantics: '+name+'/'+field)
        if item['availability'] not in ('supported', 'unsupported', 'not_applicable'):
            raise ValueError('unknown metric availability')
        if item['value_type'] not in ('boolean', 'integer', 'scalar'):
            raise ValueError('unknown metric value type')
        if item['availability'] != 'supported' and not item.get('reason'):
            raise ValueError('unavailable capability needs a reason')
        if item['quantity'] == 'physical_energy' and item['unit'] != 'J':
            raise ValueError('physical energy must be converted to joules')
    return catalog


def measurement(catalog, name, value=None, status=None, reason=None):
    item = catalog[name]
    if status is None:
        status = 'measured' if value is not None else 'unavailable'
    if status not in STATUSES:
        raise ValueError('unknown measurement status')
    if status != 'measured':
        if value is not None or not isinstance(reason, str) or not reason:
            raise ValueError('missing/nonapplicable data needs null value and reason')
        return dict(status=status, value=None, reason=reason)
    if item['availability'] != 'supported':
        raise ValueError('cannot measure an unsupported metric')
    kind = item['value_type']
    valid = type(value) is bool if kind == 'boolean' else type(value) is int if kind == 'integer' else (
        type(value) in (int, float) and math.isfinite(value))
    if not valid or (item.get('nonnegative') and value < 0):
        raise ValueError('invalid native scalar: '+name)
    return dict(status='measured', value=value)


def normalize_measurements(catalog, values):
    if not isinstance(values, dict) or set(values)-set(catalog):
        raise ValueError('undeclared native diagnostic metric')
    result = {}
    for name, item in catalog.items():
        row = values.get(name)
        if row is None:
            status = 'not_applicable' if item['availability'] == 'not_applicable' else 'unavailable'
            row = dict(status=status, value=None, reason=item.get('reason', 'supported field absent from native sample'))
        if not isinstance(row, dict) or set(row)-{'value', 'status', 'reason'} or 'status' not in row:
            raise ValueError('explicit diagnostic measurement status required')
        result[name] = measurement(catalog, name, **row)
    return result


def comparable(left, right):
    """Conservative semantic eligibility, NOT proof two experiments are comparable.

    Equal names or units alone never suffice. The experiment must additionally
    establish matching physical tasks, populations and discretization policies.
    """
    validate_catalog({'left': left, 'right': right})
    return (left['availability'] == right['availability'] == 'supported' and
            all(left[k] == right[k] for k in SEMANTIC_FIELDS + ('value_type',)))
