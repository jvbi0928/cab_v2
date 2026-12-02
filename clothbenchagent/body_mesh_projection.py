"""Explicit whole-component surface projection with stable vertex identity.

There is no anatomical classifier here. Callers must name the reviewed source
components, retain their provenance, and apply one mapping to every motion pose.
"""


def component_vertices(vertex_count, faces, seed):
    if type(seed) is not int or not 0 <= seed < vertex_count:
        raise ValueError('valid explicit component seed required')
    neighbors = [set() for _ in range(vertex_count)]
    for face in faces:
        if len(face) != 3 or len(set(face)) != 3 or any(type(i) is not int or not 0 <= i < vertex_count for i in face):
            raise ValueError('valid integer triangle topology required')
        for i in face:
            neighbors[i].update(j for j in face if j != i)
    if any(not row for row in neighbors):
        raise ValueError('unused body vertex is not a surface component')
    found = {seed}; pending = [seed]
    while pending:
        for other in neighbors[pending.pop()] - found:
            found.add(other); pending.append(other)
    return sorted(found)


def retained_vertices(vertex_count, faces, removed_component_seeds):
    if (not isinstance(removed_component_seeds, list) or not removed_component_seeds
            or any(type(i) is not int for i in removed_component_seeds)
            or len(set(removed_component_seeds)) != len(removed_component_seeds)):
        raise ValueError('explicit distinct removed component seeds required')
    removed = set()
    for seed in removed_component_seeds:
        ids = set(component_vertices(vertex_count, faces, seed))
        if ids & removed:
            raise ValueError('same component selected more than once')
        removed.update(ids)
    keep = [i for i in range(vertex_count) if i not in removed]
    if not keep:
        raise ValueError('cannot remove the entire body')
    return keep


def project_mesh(mesh, keep):
    """Subset coordinates unchanged, never cut triangles, smooth or interpolate."""
    vertices = mesh['vertices']; faces = mesh['faces']
    if (not isinstance(keep, list) or not keep
            or any(type(i) is not int or not 0 <= i < len(vertices) for i in keep)
            or sorted(set(keep)) != keep):
        raise ValueError('sorted distinct source vertex mapping required')
    mapping = {old: new for new, old in enumerate(keep)}
    selected = []
    for face in faces:
        if len(face) != 3 or len(set(face)) != 3 or any(type(i) is not int or not 0 <= i < len(vertices) for i in face):
            raise ValueError('valid integer triangle topology required')
        included = [i in mapping for i in face]
        if any(included) and not all(included):
            raise ValueError('projection would cut a connected body surface')
        if all(included):
            selected.append([mapping[i] for i in face])
    if not selected or set(i for f in selected for i in f) != set(range(len(keep))):
        raise ValueError('nonempty fully referenced projected surface required')
    return dict(vertices=[list(vertices[i]) for i in keep], faces=selected)


def verify_pose_topology(body, pose):
    if len(pose['vertices']) != len(body['vertices']) or pose['faces'] != body['faces']:
        raise ValueError('motion pose does not preserve source body vertex identity/topology')
