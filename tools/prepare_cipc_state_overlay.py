"""Generate a reviewed, isolated header overlay; never edit the native repo."""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_effective_port import SOURCES
from clothbenchagent.contracts.scene_package import file_digest,immutable_json

HOOK='''    // Read-only witness; the lifetime counter is deliberately NOT resettable.
    ++CBA_Integrator_Calls();
    if (PARAMETER::Get<bool>("CBA.observe", false)) {
        CBA_Last_Input_JSON().clear();
        if constexpr (std::is_same<T,double>::value && dim==3 && !KL && !elasticIPC && !flow) {
            if (seg.empty() && !tet.size && !tetAttr.size && !tetElasticityAttr.size &&
                rod.empty() && rodInfo.empty() && rodHinge.empty() && rodHingeInfo.empty() &&
                stitchInfo.empty() && stitchRatio.empty() && particle.empty() && !staticSolve)
                CBA_Record_Input(CBA_Shell_Input(X,nodeAttr,Elem,DBC,elemAttr,elasticityAttr,M,b,
                    edge2tri,edgeStencil,edgeInfo,thickness,bendingStiffMult,fiberStiffMult,fiberLimit,
                    s,sHat,kappa_s,h,NewtonTol,withCollision,dHat2,kappaVec,mu,epsv2,fricIterAmt,
                    compNodeRange,muComp,staticSolve));
        }
    }
'''

FIXED_VOLUME_GATE='''            // Observation-only extension: all volume DOFs must be fixed.
            // No solver state, mass, force, material or timestep is changed.
            bool cbaFixedVolume = false;
            if (PARAMETER::Get<bool>("CBA.observe_fixed_volumes", false) && tet.size &&
                tetAttr.size == tet.size && tetElasticityAttr.size == tet.size) {
                std::vector<bool> cbaFixed(X.size, false);
                DBC.Each([&](int, auto data) {
                    auto& [c] = data;
                    int v = (int)c[0];
                    if (v >= 0 && v < X.size && c[0] == v) cbaFixed[v] = true;
                });
                cbaFixedVolume = true;
                tet.Each([&](int, auto data) {
                    auto& [cell] = data;
                    for (int k=0; k<4; ++k)
                        if (cell[k] < 0 || cell[k] >= X.size || !cbaFixed[cell[k]]) cbaFixedVolume = false;
                });
            }
'''


def prepare(repository,output,fixed_volumes=False):
    repository,output=Path(repository),Path(output).absolute()
    if output.exists() or output!=output.resolve():raise ValueError('new nonredirected output required')
    for name,sha in SOURCES.items():
        if file_digest(repository/name)!=sha:raise ValueError('native source differs: '+name)
    headers={}
    for name in ('IMPLICIT_EULER.h','DISCRETE_SHELL.h'):
        headers[name]=(repository/'Library/FEM/Shell'/name).read_text()
    old='#include <FEM/Shell/CBA_OBSERVATION.h>'
    assert headers['IMPLICIT_EULER.h'].count(old)==1
    headers['IMPLICIT_EULER.h']=headers['IMPLICIT_EULER.h'].replace(old,old+'\n#include <FEM/Shell/CBA_SHELL_STATE.h>')
    old='    Eigen::setNbThreads(1);'
    assert headers['IMPLICIT_EULER.h'].count(old)==1
    hook=HOOK
    if fixed_volumes:
        before='            if (seg.empty() && !tet.size && !tetAttr.size && !tetElasticityAttr.size &&'
        after='            if (seg.empty() && ((!tet.size && !tetAttr.size && !tetElasticityAttr.size) || cbaFixedVolume) &&'
        assert hook.count(before)==1
        hook=hook.replace(before,FIXED_VOLUME_GATE+after)
    headers['IMPLICIT_EULER.h']=headers['IMPLICIT_EULER.h'].replace(old,hook+old)
    old='    shell_m.def("CBA_Runtime_Snapshot", &CBA_Runtime_Snapshot);'
    assert headers['DISCRETE_SHELL.h'].count(old)==1
    headers['DISCRETE_SHELL.h']=headers['DISCRETE_SHELL.h'].replace(old,old+'\n    shell_m.def("CBA_Shell_Input", &CBA_Shell_Input);\n    shell_m.def("CBA_Input_Trace", &CBA_Input_Trace);')
    headers['CBA_SHELL_STATE.h']=(ROOT/'native_patches/CBA_SHELL_STATE.h').read_text()
    dest=output/'FEM/Shell';dest.mkdir(parents=True)
    for name,content in headers.items():
        with (dest/name).open('x') as stream:stream.write(content)
    return {p.relative_to(output).as_posix():file_digest(p) for p in sorted(output.rglob('*.h'))}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repository',required=True);p.add_argument('--output',required=True)
    p.add_argument('--fixed-volumes',action='store_true',help='Observation-only fixed-tetrahedron input witness; separate reviewed build required')
    a=p.parse_args();print(prepare(a.repository,a.output,a.fixed_volumes))
