"""Patch/IO contract tests; native parity evidence is recorded separately."""
from pathlib import Path
import sys
import pytest
from clothbenchagent import cipc_upstream_observer as observer
from clothbenchagent.native_driver_io import construct
from tests.test_scene_package_pipeline import tmp_path


def test_additions_strip_back_to_exact_source_and_fail_closed(tmp_path):
    originals={
        'FEM/Shell/IMPLICIT_EULER.h':'#include <deque>\nvoid f() {\n    Eigen::setNbThreads(1);\n    return PNIter;\n}\n',
        'FEM/Shell/DISCRETE_SHELL.h':'namespace JGSL {\n    shell_m.def("Add_Shell", &f);\n}\n',
        'Math/VECTOR.h':'x.def(py::init<int, int, int, int>());\n'}
    for name,content in originals.items():
        p=tmp_path/'Library'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content)
    generated=observer.overlay_contents(tmp_path)
    assert len(generated)==6
    for name,content in originals.items():assert observer.strip_additions(generated[name])==content
    header=tmp_path/'Library/Math/VECTOR.h';header.write_text('changed unsupported ABI')
    with pytest.raises(ValueError,match='binding'):observer.overlay_contents(tmp_path)


def test_read_only_scope_does_not_add_solver_policies():
    text=observer.ENTRY+observer.COMPLETION+observer.BINDINGS+observer.VECTOR_READ
    for forbidden in ('Rayleigh','CG','NNExclusion','NewtonTol =','h =','kappaVec[0] =','Terminate", true'):
        assert forbidden not in text


def test_native_io_override_preserves_defaults_and_original_methods(tmp_path):
    argv=sys.argv
    class Driver:
        def __init__(self,precision,dim):
            assert sys.argv==['cba_native']
            self.precision=precision;self.dim=dim;self.dt=.04;self.frame_num=100
            self.output_folder='native/relative/';self.register_logger()
        def register_logger(self):self.logged_path=self.output_folder
        def advance_one_time_step(self,dt):return dt*2
    sim=construct(Driver,['double',3],tmp_path/'out')
    assert sys.argv is argv
    assert sim.output_folder==str(tmp_path/'out')+'/'==sim.logged_path
    assert sim.dt==.04 and sim.frame_num==100 and sim.dim==3
    assert type(sim).advance_one_time_step is Driver.advance_one_time_step
    assert sim.advance_one_time_step(.04)==.08


def test_native_cli_is_restored_when_initialization_fails(tmp_path):
    argv=sys.argv
    class Bad:
        def __init__(self):raise RuntimeError('native failure')
        def register_logger(self):pass
    with pytest.raises(RuntimeError,match='native failure'):construct(Bad,[],tmp_path/'out')
    assert sys.argv is argv


def test_export_comparison_is_not_fake_byte_equality_and_detects_real_drift(tmp_path):
    from tools.validate_upstream_observer import compare_exports
    a=tmp_path/'a';b=tmp_path/'b';a.mkdir();b.mkdir()
    for p in (a,b):
        (p/'counter.txt').write_text('4 0\n')
        (p/'residual.txt').write_text('4 0 0 0 0.0001\n')
    (a/'shell.obj').write_text('v 1.000000e+00 0.000000e+00 0.000000e+00\nf 1 2 3\n')
    (b/'shell.obj').write_text('v 1.000001e+00 1.000000e-12 0.000000e+00\nf 1 2 3\n')
    r=compare_exports(a,b)
    assert not r['all_exported_bytes_equal'] and r['maximum_position_error_m']==1e-6
    (b/'shell.obj').write_text('v 1.000010e+00 0.000000e+00 0.000000e+00\nf 1 2 3\n')
    with pytest.raises(ValueError,match='position difference'):compare_exports(a,b)
    (b/'shell.obj').write_text((a/'shell.obj').read_text())
    (b/'counter.txt').write_text('5 0\n')
    with pytest.raises(ValueError,match='iteration/contact'):compare_exports(a,b)


def test_optional_garment_repository_does_not_override_or_block_ordinary(tmp_path):
    import json
    from tools.run_workspace_scene import optional_wearable_runtime
    cfg=tmp_path/'garment.json';cfg.write_text(json.dumps(dict(native_repository=str(tmp_path/'old'))))
    value,gap=optional_wearable_runtime(tmp_path/'official',dict(garment_runtime=str(cfg)),dict(garment=True))
    assert value is None and gap['status']=='UNAVAILABLE' and 'no solver substitution' in gap['reason']
