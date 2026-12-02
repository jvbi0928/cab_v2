"""Input/export format checks; no native physics is simulated here."""
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.repository_adapter_runtime import _initial_comparison


def vtk(x=1.,tet='0 1 2 3'):
    return ('# vtk DataFile Version 2.0\nfixture\nASCII\nDATASET UNSTRUCTURED_GRID\n'
        'POINTS 4 double\n0 0 0\n%s 0 0\n0 1 0\n0 0 1\n'
        'CELLS 1 5\n4 %s\nCELL_TYPES 1\n10\n')%(x,tet)


def test_volume_input_cannot_be_replaced_or_retopologized(tmp_path):
    inputs=tmp_path/'inputs';inputs.mkdir();states=tmp_path/'states';states.mkdir()
    (inputs/'body.vtk').write_text(vtk());(states/'body.vtk').write_text(vtk())
    task=dict(objects=[dict(id='body',asset='mesh')],assets=dict(mesh=dict(
        path='/inputs/body.vtk',format='vtk-legacy-ascii-tet4-v1')))
    objects=dict(body=dict(retained_path='body.vtk',format='vtk-legacy-ascii-tet4-v1'))
    assert _initial_comparison(task,inputs,states,objects)['body']['status']=='PASS'
    (states/'body.vtk').write_text(vtk(x=1.2))
    assert _initial_comparison(task,inputs,states,objects)['body']['status']=='FAIL'
    (states/'body.vtk').write_text(vtk(tet='1 0 3 2'))
    assert _initial_comparison(task,inputs,states,objects)['body']['status']=='FAIL'
    objects['body']['format']='obj-tri-v1'
    assert _initial_comparison(task,inputs,states,objects)['body']['status']=='UNKNOWN'


def test_reference_comparison_checks_full_volume_topology(tmp_path):
    from clothbenchagent.adapter_reference_validation import compare_sequences
    from clothbenchagent.contracts.scene_package import file_digest
    a=tmp_path/'a';b=tmp_path/'b';a.mkdir();b.mkdir()
    def rows(folder,text):
        p=folder/'body.vtk';p.write_text(text)
        return [dict(seq=0,reported_time=0.,objects=dict(body=dict(
            retained_path=p.name,format='vtk-legacy-ascii-tet4-v1',sha256=file_digest(p))))]
    left=rows(a,vtk());right=rows(b,vtk())
    assert compare_sequences(a,left,b,right)['status']=='PASS'
    right=rows(b,vtk(tet='1 0 3 2'))
    assert compare_sequences(a,left,b,right)['status']=='FAIL'
    right=rows(b,vtk(x=1.2))
    assert compare_sequences(a,left,b,right)['status']=='FAIL'
