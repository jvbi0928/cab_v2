"""Independent garments sharing a scene, never implicitly sewn into a jumpsuit."""
from copy import deepcopy
import re

from .garment_library import CATALOG, audit_pattern, canonical_pattern


def validate_items(items):
    if not isinstance(items,list) or not 2 <= len(items) <= 8:
        raise ValueError('outfit requires 2..8 explicit garment items')
    seen=set()
    for item in items:
        if not isinstance(item,dict) or set(item)!={'id','style','design_overrides'}:
            raise ValueError('exact outfit item fields required')
        name=item['id']
        if not isinstance(name,str) or not re.fullmatch('[a-z][a-z0-9_]{0,31}',name) or name in seen:
            raise ValueError('distinct safe garment identifiers required')
        seen.add(name)
        if not isinstance(item['style'],str) or item['style'] not in CATALOG or not isinstance(item['design_overrides'],dict):
            raise ValueError('reviewed catalog garment and explicit overrides required')
    return deepcopy(items)


def compose_patterns(items, patterns):
    """Namespace exact material panels and seams; do not introduce any new seam."""
    items=validate_items(items)
    if set(patterns)!={i['id'] for i in items}:
        raise ValueError('one resolved pattern per garment required')
    properties=None;panels={};stitches=[];owners={};components=[]
    for item in items:
        source=canonical_pattern(patterns[item['id']]);audit_pattern(source)
        if source.get('parameters') or source.get('parameter_order'):
            raise ValueError('resolved patterns without unapplied parameters required')
        if properties is None:properties=deepcopy(source['properties'])
        if source['properties']!=properties:
            raise ValueError('incompatible paper units or conventions')
        rename={name:item['id']+'__'+name for name in source['pattern']['panels']}
        for name,panel in source['pattern']['panels'].items():
            key=rename[name]
            if key in panels:raise ValueError('panel namespace collision')
            panels[key]=deepcopy(panel)
            owners[key]=dict(garment_id=item['id'],source_panel=name)
        for seam in source['pattern']['stitches']:
            seam=deepcopy(seam)
            for end in seam[:2]:end['panel']=rename[end['panel']]
            stitches.append(seam)
        components.append(dict(id=item['id'],style=item['style'],panels=sorted(rename.values()),
            seam_pairs=len(source['pattern']['stitches'])))
    result=canonical_pattern(dict(properties=properties,parameters={},parameter_order=[],
        pattern=dict(panels=panels,stitches=stitches)))
    result['garment_composition']=dict(schema='independent-garment-composition-v1',
        components=components,panel_sources=owners,inter_garment_stitches=0)
    validate_composition(result)
    return result


def validate_composition(pattern):
    audit_pattern(pattern)
    composition=pattern['garment_composition'];owners=composition['panel_sources']
    if composition['schema']!='independent-garment-composition-v1' or composition['inter_garment_stitches']!=0:
        raise ValueError('only explicitly independent garment composition supported')
    if set(owners)!=set(pattern['pattern']['panels']):
        raise ValueError('complete garment ownership required')
    components=composition['components'];ids=[c['id'] for c in components]
    if len(ids)!=len(set(ids)) or not 2<=len(ids)<=8:
        raise ValueError('distinct garment components required')
    for component in components:
        names={p for p,o in owners.items() if o['garment_id']==component['id']}
        if not names or names!=set(component['panels']) or len(names)!=len(component['panels']):
            raise ValueError('garment panel ownership differs')
    if any(o['garment_id'] not in ids for o in owners.values()):
        raise ValueError('unknown garment owner')
    counts={i:0 for i in ids}
    for seam in pattern['pattern']['stitches']:
        a,b=[owners[e['panel']]['garment_id'] for e in seam[:2]]
        if a!=b:raise ValueError('inter-garment stitching is forbidden for an outfit')
        counts[a]+=1
    if any(c['seam_pairs']!=counts[c['id']] for c in components):
        raise ValueError('garment seam count changed')
    return composition


def mesh_garment_owners(mesh):
    """Exact vertex/face partition, also disallow crossing seams after indexing."""
    composition=mesh.get('garment_composition')
    if composition is None:return None
    ids={c['id'] for c in composition['components']};n=len(mesh['rest'])
    vertices=[None]*n;faces=[None]*len(mesh['faces'])
    for p in mesh['panels']:
        owner=composition['panel_sources'][p['name']]['garment_id']
        if owner not in ids or p.get('garment_id')!=owner:raise ValueError('invalid garment mesh owner')
        start=p['vertex_start'];end=start+p['vertex_count']
        if not 0<=start<end<=n:raise ValueError('invalid garment vertex range')
        for i in range(start,end):
            if vertices[i] is not None:raise ValueError('overlapping vertex ownership')
            vertices[i]=owner
        first=p['face_start'];last=first+p['face_count']
        if not 0<=first<last<=len(faces):raise ValueError('invalid garment face range')
        for i in range(first,last):
            if faces[i] is not None or any(v<start or v>=end for v in mesh['faces'][i]):
                raise ValueError('overlapping or cross-panel faces')
            faces[i]=owner
    if None in vertices or None in faces:raise ValueError('incomplete garment mesh ownership')
    for a,b,c,t in mesh['constraints']:
        if not (0<=a<n and 0<=b<n and 0<=c<n) or len({vertices[a],vertices[b],vertices[c]})!=1:
            raise ValueError('cross-garment native stitch')
    return dict(vertex_owners=vertices,face_owners=faces)
