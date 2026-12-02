"""Repository-independent engineering garments from explicit paper panels.

These are box-cut shirts/hoodies and a conical skirt, not fitted fashion design
or a sewing dynamics simulation. Assembly uses explicit panel correspondences,
never nearest-position welding or an imported ARCSim garment. Units are meters.
"""
import math

from .contracts.scene_package import digest, number
from .contracts.strict_io import exact_fields

PROFILE = 'parametric-sewn-garment-v1'


def validate_parameters(kind, dimensions, resolution):
    common = {'body_width', 'body_length', 'body_depth', 'sleeve_length', 'sleeve_width', 'neck_width', 'neck_drop'}
    fields = ({'waist_radius', 'hem_radius', 'length'} if kind == 'skirt' else
              common if kind == 'tshirt' else common | {'hood_width', 'hood_height', 'hood_depth'} if kind == 'hoodie' else None)
    if fields is None:
        raise ValueError('registered skirt, tshirt or hoodie pattern required')
    exact_fields(dimensions, fields)
    if any(not .001 <= number(value) <= 5 for value in dimensions.values()) or not .005 <= number(resolution) <= .2:
        raise ValueError('garment dimensions/resolution outside bounded meter profile')
    if kind == 'skirt':
        if dimensions['hem_radius'] < dimensions['waist_radius']:
            raise ValueError('v1 skirt must be cylindrical or flare toward hem')
    elif not (dimensions['neck_width'] < dimensions['body_width'] and
              dimensions['neck_drop'] < dimensions['sleeve_width'] < dimensions['body_length']):
        raise ValueError('neck and sleeve dimensions must fit the shirt outline')
    # Conservative upper bound before allocating grid/pattern arrays.
    if (sum(dimensions.values()) / resolution)**2 > 500000:
        raise ValueError('garment discretization exceeds bounded vertex-work profile')


def _length(vector):
    return math.sqrt(sum(v*v for v in vector))


def _subtract(a, b):
    return [x-y for x, y in zip(a, b)]


def _planar_coordinates(points):
    origin = points[0]
    u = next((_subtract(p, origin) for p in points[1:] if _length(_subtract(p, origin)) > 1e-12), None)
    if u is None:
        raise ValueError('degenerate pattern panel')
    u = [v/_length(u) for v in u]
    v = None
    for p in points[1:]:
        d = _subtract(p, origin)
        parallel = sum(a*b for a, b in zip(d, u))
        perpendicular = [a-parallel*b for a, b in zip(d, u)]
        if _length(perpendicular) > 1e-12:
            v = [a/_length(perpendicular) for a in perpendicular]
            break
    if v is None:
        raise ValueError('collinear pattern panel')
    uv = []
    for p in points:
        d = _subtract(p, origin)
        a, b = sum(x*y for x, y in zip(d, u)), sum(x*y for x, y in zip(d, v))
        if _length([d[i]-a*u[i]-b*v[i] for i in range(3)]) > 1e-9:
            raise ValueError('nonplanar box-garment panel cannot masquerade as an exact flat paper pattern')
        uv.append([a, b])
    return uv


class _Assembly:
    def __init__(self):
        self.vertices, self.faces, self.texcoords, self.face_uv = [], [], [], []
        self.panels, self.face_panels = {}, []

    def panel(self, name, points, faces, anchors=None, uv=None):
        anchors = anchors or {}
        ids = []
        for i, point in enumerate(points):
            if i in anchors:
                gid = anchors[i]
                if _length(_subtract(point, self.vertices[gid])) > 1e-12:
                    raise ValueError('explicit seam endpoints disagree')
                point = self.vertices[gid]
                points[i] = list(point)
            else:
                gid = len(self.vertices)
                self.vertices.append(list(point))
            ids.append(gid)
        uv = uv if uv is not None else _planar_coordinates(points)
        offset = len(self.texcoords)
        self.texcoords.extend(uv)
        self.panels[name] = {'material_vertices': uv, 'triangles': faces, 'assembly_vertex_ids': ids}
        self.faces.extend([[ids[i] for i in face] for face in faces])
        self.face_uv.extend([[offset+i for i in face] for face in faces])
        self.face_panels.extend([name]*len(faces))
        return ids

    def strip(self, name, bottom, top, rows, cache, top_ids=None):
        count = len(bottom)
        points, anchors, faces = [], {}, []
        for j in range(rows+1):
            for i, gid in enumerate(bottom):
                low, high = self.vertices[gid], top[i]
                k = j*count+i
                points.append([a+(b-a)*j/rows for a, b in zip(low, high)])
                if j == 0:
                    anchors[k] = gid
                elif j == rows and top_ids is not None:
                    anchors[k] = top_ids[i]
                elif (gid, j) in cache:
                    anchors[k] = cache[(gid, j)]
                if i and j:
                    a, b, c, d = k-count-1, k-count, k-1, k
                    # Opposite orientation to the existing boundary edge.
                    faces.extend([[b, a, c], [b, c, d]])
        ids = self.panel(name, points, faces, anchors)
        for j in range(rows+1):
            for i, gid in enumerate(bottom):
                cache[(gid, j)] = ids[j*count+i]
        return ids[-count:]


def _edges(faces):
    edges = {}
    for fi, face in enumerate(faces):
        for k in range(3):
            a, b = face[k], face[(k+1) % 3]
            edges.setdefault(tuple(sorted((a, b))), []).append((fi, k, a, b))
    return edges


def _boundaries(faces):
    edges = [items[0][2:] for items in _edges(faces).values() if len(items) == 1]
    following = {}
    for a, b in edges:
        if a in following:
            raise ValueError('garment boundary branches')
        following[a] = b
    loops = []
    while following:
        first = min(following)
        loop, current = [], first
        while True:
            loop.append(current)
            if current not in following:
                raise ValueError('garment boundary is open or inconsistently oriented')
            current = following.pop(current)
            if current == first:
                break
        loops.append(loop)
    return loops


def _axis(knots, resolution):
    values = [knots[0]]
    for a, b in zip(knots, knots[1:]):
        count = max(1, int(math.ceil((b-a)/resolution)))
        values.extend([a+(b-a)*i/count for i in range(1, count+1)])
        values[-1] = b
    return values


def _shirt(kind, p, resolution):
    a = _Assembly()
    width, length, depth = p['body_width'], p['body_length'], p['body_depth']
    sleeve, sleeve_width, neck = p['sleeve_length'], p['sleeve_width'], p['neck_width']
    xs = _axis([-width/2-sleeve, -width/2, -neck/2, neck/2, width/2, width/2+sleeve], resolution)
    ys = _axis([0, length-sleeve_width, length-p['neck_drop'], length], resolution)
    maps = []
    for front in (True, False):
        cells = []
        for j in range(len(ys)-1):
            for i in range(len(xs)-1):
                x, y = (xs[i]+xs[i+1])/2, (ys[j]+ys[j+1])/2
                if abs(x) > width/2 and y < length-sleeve_width:
                    continue
                if front and abs(x) < neck/2 and y > length-p['neck_drop']:
                    continue
                cells.append([(i, j), (i+1, j), (i+1, j+1), (i, j+1)])
        keys = sorted({key for cell in cells for key in cell})
        lookup = {key: i for i, key in enumerate(keys)}
        points = [[xs[i], ys[j], depth/2 if front else -depth/2] for i, j in keys]
        faces = []
        for cell in cells:
            q = [lookup[key] for key in cell]
            faces.extend([[q[0], q[1], q[2]], [q[0], q[2], q[3]]] if front else
                         [[q[0], q[2], q[1]], [q[0], q[3], q[2]]])
        ids = a.panel('front' if front else 'back', points, faces, uv=[[xs[i], ys[j]] for i, j in keys])
        maps.append({key: ids[i] for i, key in enumerate(keys)})
    front_map, back_map = maps
    inverse = {gid: key for key, gid in front_map.items()}
    front_edges = [row[0][2:] for row in _edges(a.faces).values()
                   if len(row) == 1 and row[0][2] in inverse and row[0][3] in inverse]
    depth_rows, cache = max(1, int(math.ceil(depth/resolution))), {}
    for index, (u, v) in enumerate(front_edges):
        pu, pv = a.vertices[u], a.vertices[v]
        hem = pu[1] == pv[1] == 0
        cuff = pu[0] == pv[0] and abs(pu[0]) == width/2+sleeve
        neck_edge = (abs(pu[0]) <= neck/2 and abs(pv[0]) <= neck/2 and
                     min(pu[1], pv[1]) >= length-p['neck_drop'])
        if hem or cuff or neck_edge:
            continue
        upper_ids = [back_map[inverse[gid]] for gid in (u, v)]
        a.strip('gusset_'+str(index), [u, v], [a.vertices[gid] for gid in upper_ids], depth_rows, cache, upper_ids)
    if kind == 'hoodie':
        top_j = len(ys)-1
        left_i, right_i = xs.index(-neck/2), xs.index(neck/2)
        left_front, right_front = front_map[(left_i, top_j)], front_map[(right_i, top_j)]
        back_chain = [back_map[(i, top_j)] for i in range(left_i, right_i+1)]
        sides = [[cache[(gid, j)] for j in range(depth_rows+1)] for gid in (left_front, right_front)]
        directed = {row[0][2:] for row in _edges(a.faces).values() if len(row) == 1}
        hood_rows = max(1, int(math.ceil(p['hood_height']/resolution)))
        hood_cache = {}
        for name, chain in zip(('hood_back', 'hood_left', 'hood_right'), [back_chain]+sides):
            if (chain[0], chain[1]) not in directed:
                chain = list(reversed(chain))
            if any((u, v) not in directed for u, v in zip(chain, chain[1:])):
                raise ValueError('hood neckline is not an actual unsewn boundary')
            top = [[a.vertices[gid][0]*p['hood_width']/neck, length+p['hood_height'],
                    a.vertices[gid][2]*p['hood_depth']/depth] for gid in chain]
            a.strip(name, chain, top, hood_rows, hood_cache)
        points, faces, anchors = [], [], {}
        count = right_i-left_i+1
        for j in range(depth_rows+1):
            for i in range(count):
                k = j*count+i
                points.append([xs[left_i+i]*p['hood_width']/neck, length+p['hood_height'],
                               -p['hood_depth']/2+p['hood_depth']*j/depth_rows])
                lower = (back_chain[i] if j == 0 else sides[0][depth_rows-j] if i == 0 else
                         sides[1][depth_rows-j] if i == count-1 else None)
                if lower is not None:
                    anchors[k] = hood_cache[(lower, hood_rows)]
                if i and j:
                    f = [k-count-1, k-count, k, k-1]
                    faces.extend([[f[0], f[2], f[1]], [f[0], f[3], f[2]]])
        a.panel('hood_crown', points, faces, anchors)
    return a


def _skirt(p, resolution):
    a = _Assembly()
    top, bottom, length = p['waist_radius'], p['hem_radius'], p['length']
    columns = max(12, int(math.ceil(2*math.pi*bottom/resolution)))
    rows = max(1, int(math.ceil(length/resolution)))
    slant = math.hypot(bottom-top, length)
    points, uv, faces, anchors = [], [], [], {}
    # The material pattern contains both slit edges; assembly closes them by
    # explicit same-panel seam correspondence, preserving distinct UV IDs.
    for j in range(rows+1):
        radius = top+(bottom-top)*j/rows
        for i in range(columns+1):
            theta = 2*math.pi*i/columns
            points.append([radius*math.cos(theta), length*(1-j/rows), radius*math.sin(theta)])
            if bottom == top:
                uv.append([top*theta, length*j/rows])
            else:
                flat_radius = radius*slant/(bottom-top)
                phi = theta*(bottom-top)/slant
                uv.append([flat_radius*math.cos(phi), flat_radius*math.sin(phi)])
            if i == columns:
                # Reuse the first material point's assembled node; never rely
                # on trigonometric equality or a nearest-position tolerance.
                points[-1] = list(points[j*(columns+1)])
            if i and j:
                k = j*(columns+1)+i
                f = [k-columns-2, k-columns-1, k, k-1]
                faces.extend([[f[0], f[1], f[2]], [f[0], f[2], f[3]]])
    # Seed assembly nodes once, then give panel() an explicit full mapping.
    for j in range(rows+1):
        for i in range(columns):
            a.vertices.append(points[j*(columns+1)+i])
        for i in range(columns+1):
            anchors[j*(columns+1)+i] = j*columns+i % columns
    a.panel('skirt_sector' if bottom != top else 'skirt_rectangle', points, faces, anchors, uv)
    return a


def generate_garment(kind, dimensions, resolution):
    validate_parameters(kind, dimensions, resolution)
    assembly = _skirt(dimensions, resolution) if kind == 'skirt' else _shirt(kind, dimensions, resolution)
    mesh = {'vertices': assembly.vertices, 'faces': assembly.faces, 'tets': [],
            'texcoords': assembly.texcoords, 'face_uv': assembly.face_uv}
    from .asset_formats import inspect_mesh
    geometry = inspect_mesh(mesh, 'shell')
    loops = _boundaries(mesh['faces'])
    if geometry['components'] != 1 or len(loops) != (2 if kind == 'skirt' else 4):
        raise ValueError('garment must be one stitched surface with exactly the intended openings')
    seams = []
    offsets, total = {}, 0
    for name, panel in assembly.panels.items():
        offsets[name] = total
        total += len(panel['material_vertices'])
    for edge, entries in _edges(mesh['faces']).items():
        if len(entries) != 2:
            continue
        sides = []
        for fi, k, u, v in entries:
            panel = assembly.face_panels[fi]
            sides.append({'panel': panel, 'material_vertices': [mesh['face_uv'][fi][k]-offsets[panel],
                mesh['face_uv'][fi][(k+1) % 3]-offsets[panel]]})
        if sides[0]['panel'] != sides[1]['panel'] or set(sides[0]['material_vertices']) != set(sides[1]['material_vertices']):
            seams.append({'assembly_edge': list(edge), 'sides': sides})
    pattern = {'schema_version': PROFILE, 'garment_type': kind, 'dimensions_m': dimensions,
        'resolution_m': resolution, 'panels': assembly.panels, 'panel_order': list(assembly.panels),
        'seams': seams, 'open_boundaries': loops,
        'initialization': 'explicit sewn rest assembly, not dynamically simulated sewing or avatar fitting',
        'external_asset_inputs': [], 'nearest_position_welding': False,
        'limitations': ['Box-cut engineering shirt/hoodie, not a fitted fashion garment.',
                       'Conical sector discretization approximates a smooth developable skirt.',
                       'Native loader/material treatment and subsequent dynamics require separate verification.']}
    mesh['garment_pattern'] = pattern
    mesh['pattern_digest'] = digest(pattern)
    return mesh


def audit_garment(mesh, pattern):
    """Reread topology, actual openings, UV charts and explicit sewing links."""
    from .asset_formats import inspect_mesh
    if (pattern.get('schema_version') != PROFILE or pattern.get('external_asset_inputs') != [] or
            pattern.get('nearest_position_welding') is not False):
        raise ValueError('registered from-scratch pattern provenance required')
    validate_parameters(pattern['garment_type'], pattern['dimensions_m'], pattern['resolution_m'])
    geometry = inspect_mesh(mesh, 'shell')
    expected_loops = 2 if pattern['garment_type'] == 'skirt' else 4
    if (geometry['components'] != 1 or _boundaries(mesh['faces']) != pattern['open_boundaries'] or
            len(pattern['open_boundaries']) != expected_loops):
        raise ValueError('exported garment openings/topology differ from paper assembly')
    if set(pattern['panel_order']) != set(pattern['panels']) or len(pattern['panel_order']) != len(pattern['panels']):
        raise ValueError('explicit unique paper panel ordering required')
    expected_faces, expected_uv, charts, owners, offsets = [], [], [], [], {}
    for name in pattern['panel_order']:
        panel = pattern['panels'][name]
        ids, uv, offset = panel['assembly_vertex_ids'], panel['material_vertices'], len(charts)
        if len(ids) != len(uv) or any(type(i) is not int or not 0 <= i < len(mesh['vertices']) for i in ids):
            raise ValueError('invalid material-to-assembly correspondence')
        charts.extend(uv)
        offsets[name] = offset
        for face in panel['triangles']:
            points = [uv[i] for i in face]
            area2 = ((points[1][0]-points[0][0])*(points[2][1]-points[0][1])-
                     (points[2][0]-points[0][0])*(points[1][1]-points[0][1]))
            if not math.isfinite(area2) or area2 == 0:
                raise ValueError('degenerate material paper triangle')
            expected_faces.append([ids[i] for i in face])
            expected_uv.append([offset+i for i in face])
            owners.append(name)
    if (mesh['faces'] != expected_faces or mesh['texcoords'] != charts or mesh['face_uv'] != expected_uv):
        raise ValueError('paper topology/material coordinates lost in export')
    expected_seams = {}
    for edge, adjacent in _edges(mesh['faces']).items():
        if len(adjacent) != 2:
            continue
        sides = []
        for fi, k, _, _ in adjacent:
            sides.append((owners[fi], tuple(mesh['face_uv'][fi][q]-offsets[owners[fi]] for q in (k, (k+1) % 3))))
        if sides[0][0] != sides[1][0] or set(sides[0][1]) != set(sides[1][1]):
            expected_seams[edge] = set(sides)
    seen = set()
    for seam in pattern['seams']:
        if len(seam['sides']) != 2:
            raise ValueError('seam requires two material edges')
        endpoints = []
        for side in seam['sides']:
            panel = pattern['panels'][side['panel']]
            endpoints.append([panel['assembly_vertex_ids'][i] for i in side['material_vertices']])
        if endpoints[0] != list(reversed(endpoints[1])) or sorted(endpoints[0]) != seam['assembly_edge']:
            raise ValueError('seam orientation or explicit vertex correspondence changed')
        edge = tuple(seam['assembly_edge'])
        sides = {(s['panel'], tuple(s['material_vertices'])) for s in seam['sides']}
        if edge in seen or expected_seams.get(edge) != sides:
            raise ValueError('duplicate, invented or incorrect paper seam')
        seen.add(edge)
    if seen != set(expected_seams):
        raise ValueError('paper assembly omits required seam correspondences')
    p = pattern['dimensions_m']
    if pattern['garment_type'] == 'skirt':
        for x, y, z in mesh['vertices']:
            expected_radius = p['hem_radius']+(p['waist_radius']-p['hem_radius'])*y/p['length']
            if not -1e-12 <= y <= p['length']+1e-12 or abs(math.hypot(x, z)-expected_radius) > 1e-10:
                raise ValueError('skirt mesh differs from independently checked dimensions')
    else:
        height = p['body_length'] + (p['hood_height'] if pattern['garment_type'] == 'hoodie' else 0)
        half_x = max(p['body_width']/2+p['sleeve_length'], p.get('hood_width', 0)/2)
        half_z = max(p['body_depth'], p.get('hood_depth', 0))/2
        expected = {'min': [-half_x, 0, -half_z], 'max': [half_x, height, half_z]}
        if any(abs(v-e) > 1e-10 for key in expected for v, e in zip(geometry['bounds'][key], expected[key])):
            raise ValueError('shirt/hoodie mesh differs from independently checked dimensions')
    return {'status': 'PASS', 'profile': PROFILE, 'pattern_digest': digest(pattern),
            'panel_count': len(pattern['panels']), 'seam_edge_count': len(pattern['seams']),
            'open_boundary_count': len(pattern['open_boundaries']), 'vertex_count': len(mesh['vertices']),
            'scope': 'paper/assembled/exported geometry only; not native dynamics acceptance'}
