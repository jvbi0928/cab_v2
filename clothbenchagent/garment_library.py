"""Data-only boundary for an optional, pinned GarmentCode pattern worker.

Pattern generation is NOT a fitted mesh, sewing simulation, or native acceptance.
The solver-independent output retains panels, curves, placement and seam pairs.
"""
from copy import deepcopy
import json
import math

UPSTREAM = 'https://github.com/maria-korosteleva/GarmentCode'
REVISION = 'd449629979028123a5c4dc9e732a2ec19b7fce31'
CATALOG = {
    'tshirt': {'meta.upper': 'Shirt', 'meta.wb': None, 'meta.bottom': None},
    'hooded_shirt': {'meta.upper': 'Shirt', 'meta.wb': None, 'meta.bottom': None,
                     'collar.component.style': 'Hood2Panels', 'sleeve.length': 0.9},
    'skirt': {'meta.upper': None, 'meta.wb': 'StraightWB', 'meta.bottom': 'Skirt2',
              'skirt.length': 0.55, 'skirt.ruffle': 1.1, 'skirt.flare': 10},
    'dress': {'meta.upper': 'Shirt', 'meta.wb': 'StraightWB', 'meta.bottom': 'Skirt2',
              'shirt.length': 1.0, 'skirt.length': 0.55, 'skirt.ruffle': 1.1,
              'skirt.flare': 10},
    'straight_pants': {'meta.upper': None, 'meta.wb': 'StraightWB', 'meta.bottom': 'Pants',
                       'pants.length': .9, 'pants.width': 1.2, 'pants.flare': 1.,
                       'pants.rise': 1., 'pants.cuff.type': None},
}


def canonical_pattern(spec):
    """Stable data artifact without changing curve or seam orientation semantics.

    Upstream traverses components through a set; JSON dictionary and seam-list
    ordering must not become an accidental asset identity. Vertex/edge order
    inside each panel and the two sides of every seam remain untouched.
    """
    data = json.loads(json.dumps(spec, allow_nan=False))
    audit_pattern(data)
    data['pattern'].pop('panel_order', None)  # upstream presentation ordering
    data['pattern']['stitches'].sort(key=lambda s: json.dumps(s, sort_keys=True))
    return data


def design_for(base, style, overrides=None):
    """Use upstream units/ratios, never interpret a ratio as metres.

    Caller overrides may tune numeric/bool leaves only. Component class selection
    stays in the reviewed catalog rather than exposing upstream globals() to input.
    """
    if style not in CATALOG:
        raise ValueError('unsupported garment style')
    result = deepcopy(base)
    for changes, is_catalog in ((CATALOG[style], True), (overrides or {}, False)):
        if not isinstance(changes, dict):
            raise ValueError('parameter overrides must be an object')
        for path, value in changes.items():
            if not isinstance(path, str) or path.startswith('left.'):
                raise ValueError('unreviewed asymmetric parameter')
            leaf = result
            try:
                for key in path.split('.'):
                    leaf = leaf[key]
                kind, bounds = leaf['type'], leaf['range']
            except (KeyError, TypeError):
                raise ValueError('unknown design parameter: ' + path)
            if kind in ('float', 'int'):
                valid = (type(value) in (float, int) and math.isfinite(value)
                         and (kind != 'int' or type(value) is int)
                         and bounds[0] <= value <= bounds[1])
            elif kind == 'bool':
                valid = type(value) is bool
            else:
                valid = is_catalog and value in bounds
            if not valid:
                raise ValueError('invalid or unreviewed parameter: ' + path)
            leaf['v'] = value
    return result


def audit_pattern(spec):
    """Structural audit independent of upstream's pattern construction classes.

    Geometric self-intersection is additionally checked by the worker. Seam
    lengths need NOT be equal (gathering is meaningful), and no nearest weld is
    inferred. This is deliberately not a native physics verdict.
    """
    if spec.get('properties', {}).get('units_in_meter') != 100:
        raise ValueError('explicit centimetre paper units required')
    pattern = spec['pattern']
    panels, stitches = pattern['panels'], pattern['stitches']
    if not 1 <= len(panels) <= 128 or not isinstance(stitches, list):
        raise ValueError('bounded nonempty pattern required')
    counts = {'panels': len(panels), 'edges': 0, 'curved_edges': 0, 'seam_pairs': len(stitches)}
    edge_keys = set()
    for name, panel in panels.items():
        vertices, edges = panel['vertices'], panel['edges']
        if not 3 <= len(vertices) <= 10000 or not 3 <= len(edges) <= 10000:
            raise ValueError('invalid panel boundary')
        for vector, dim in [(v, 2) for v in vertices] + [(panel['rotation'], 3), (panel['translation'], 3)]:
            if len(vector) != dim or any(type(x) not in (int, float) or not math.isfinite(x) for x in vector):
                raise ValueError('finite panel geometry required')
        for i, edge in enumerate(edges):
            a, b = edge['endpoints']
            if (type(a) is not int or type(b) is not int or a == b or
                    not 0 <= a < len(vertices) or not 0 <= b < len(vertices) or
                    b != edges[(i+1) % len(edges)]['endpoints'][0]):
                raise ValueError('panel boundary must be an ordered closed loop')
            if 'curvature' in edge:
                curve = edge['curvature']
                if not isinstance(curve, dict) or set(curve) != {'type', 'params'}:
                    raise ValueError('explicit supported curve representation required')
                kind, params = curve['type'], curve['params']
                if kind in ('quadratic', 'cubic'):
                    if (not isinstance(params, list) or len(params) != (1 if kind == 'quadratic' else 2)
                            or any(not isinstance(p, list) or len(p) != 2 or
                                   any(type(x) not in (int,float) or not math.isfinite(x) for x in p) for p in params)):
                        raise ValueError('finite Bezier control points required')
                elif kind == 'circle':
                    if (not isinstance(params, list) or len(params) != 3 or
                            type(params[0]) not in (int,float) or not math.isfinite(params[0]) or params[0] <= 0 or
                            any(type(x) not in (int,bool) or x not in (0,1) for x in params[1:])):
                        raise ValueError('invalid circular-arc parameters')
                else:
                    raise ValueError('unsupported paper curve')
            counts['edges'] += 1
            counts['curved_edges'] += int('curvature' in edge)
            edge_keys.add((name, i))
    used = set()
    for seam in stitches:
        if len(seam) not in (2, 3) or (len(seam) == 3 and seam[2] != 'right_wrong'):
            raise ValueError('unsupported seam orientation')
        sides = []
        for side in seam[:2]:
            key = (side['panel'], side['edge'])
            if type(side['edge']) is not int or key not in edge_keys or key in used:
                raise ValueError('missing or multiply stitched edge')
            used.add(key); sides.append(key)
        if sides[0] == sides[1]:
            raise ValueError('self seam')
    counts['unstitched_edges'] = len(edge_keys - used)
    return counts
