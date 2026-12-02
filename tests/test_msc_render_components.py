import copy
import pytest
from tools.render_msc_closed_loop import bind_component_types, split_native_geometry, display_component_order


def components():
    names = ['base'] + ['layer_'+str(i) for i in range(1,6)] + ['ball']
    loaded = [{'object_id': name, 'range': [i*3,i,(i+1)*3,i+1], 'sha256': str(i)} for i,name in enumerate(names)]
    observed = [dict(object_id=row['object_id'], range=row['range'], asset_sha256=row['sha256'],
                     representation='cloth' if i<6 else 'deformable') for i,row in enumerate(loaded)]
    return loaded, observed


def test_semantic_object_ids_use_native_representation_not_prefix():
    loaded, observed = components()
    typed = bind_component_types(loaded, observed)
    vertices = [[i,0,0] for i in range(21)]
    faces = [[3*i,3*i+1,3*i+2] for i in range(6)]
    volume = [[0,0,0],[1,0,0],[0,1,0]]
    groups = split_native_geometry(typed,vertices,faces,volume,[[0,1,2]])
    assert [row[0] for row in groups] == [row['object_id'] for row in loaded]
    assert all(group[2] == [[0,1,2]] for group in groups)
    assert groups[-1][1] == volume
    assert all('representation' not in row for row in loaded)


@pytest.mark.parametrize('kind', ['sha', 'range', 'duplicate', 'representation'])
def test_component_evidence_mismatch_is_rejected(kind):
    loaded, observed = components()
    observed = copy.deepcopy(observed)
    if kind == 'sha': observed[0]['asset_sha256'] = 'wrong'
    elif kind == 'range': observed[0]['range'][2] += 1
    elif kind == 'duplicate': observed.append(observed[0])
    else: observed[0]['representation'] = 'deformable'
    with pytest.raises(ValueError): bind_component_types(loaded, observed)


def test_cross_component_face_is_rejected():
    loaded, observed = components()
    typed = bind_component_types(loaded, observed)
    with pytest.raises(ValueError, match='component export mapping'):
        split_native_geometry(typed, [[i,0,0] for i in range(21)],
                              [[3*i,3*i+1,3*i+2] for i in range(6)] + [[0,3,6]],
                              [[0,0,0],[1,0,0],[0,1,0]], [[0,1,2]])


def test_colors_follow_initial_native_height_not_agent_names_or_load_order():
    loaded,observed=components();typed=bind_component_types(loaded,observed)
    snapshot={'nodes':[{'id':i,'position':[0,(i//3)*.1,0]} for i in range(21)]}
    before=copy.deepcopy(typed)
    scrambled=[typed[i] for i in (3,6,5,0,2,1,4)]
    assert display_component_order(scrambled,snapshot)==typed
    assert typed==before


def test_preview_accepts_fewer_cloth_layers_without_name_assumptions():
    loaded,observed=components()
    loaded=loaded[:4]+loaded[-1:];observed=observed[:4]+observed[-1:]
    typed=bind_component_types(loaded,observed)
    groups=split_native_geometry(typed,[[i,0,0] for i in range(21)],
        [[3*i,3*i+1,3*i+2] for i in range(4)],[[0,0,0],[1,0,0],[0,1,0]],[[0,1,2]])
    assert len(groups)==5 and groups[-1][0]=='ball'


def test_pure_cloth_preview_needs_no_invented_volume():
    loaded,observed=components();typed=bind_component_types(loaded[:1],observed[:1])
    groups=split_native_geometry(typed,[[0,0,0],[1,0,0],[0,0,1]],[[0,1,2]],[],[])
    assert len(groups)==1
    with pytest.raises(ValueError,match='undeclared volume'):
        split_native_geometry(typed,groups[0][1],groups[0][2],[[0,0,0]],[[0,0,0]])


def test_garment_and_fixed_surface_both_use_actual_shell_export():
    loaded,observed=components();loaded=loaded[:2];observed=observed[:2]
    observed[1]['representation']='rigid_surface'
    typed=bind_component_types(loaded,observed)
    vertices=[[i,0,0] for i in range(6)]
    groups=split_native_geometry(typed,vertices,[[0,1,2],[3,4,5]],[],[])
    assert groups[0][1]==vertices[:3] and groups[1][1]==vertices[3:]
    assert all(g[2]==[[0,1,2]] for g in groups)
