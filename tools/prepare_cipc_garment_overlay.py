"""Isolated sewn-shell witness plus reviewed weighted seam collision policy.

The collision change is explicit, not described as observer-only parity.
Original native sources and earlier binaries remain untouched.
"""
import argparse
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_effective_port import SOURCES
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from tools.prepare_cipc_state_overlay import HOOK


ENTRY='''
    if (PARAMETER::Get<bool>("CBA.garment_trace", false)) {
        CBA_Garment_Entry_JSON().clear(); CBA_Garment_Completion_JSON().clear();
        if constexpr (std::is_same<T,double>::value && dim==3 && !KL && !elasticIPC && !flow) {
            if (seg.empty() && !tet.size && !tetAttr.size && !tetElasticityAttr.size &&
                rod.empty() && rodInfo.empty() && rodHinge.empty() && rodHingeInfo.empty() &&
                !stitchInfo.empty() && particle.empty() && !staticSolve)
                CBA_Garment_Entry(CBA_Shell_Input(X,nodeAttr,Elem,DBC,elemAttr,elasticityAttr,M,b,
                    edge2tri,edgeStencil,edgeInfo,thickness,bendingStiffMult,fiberStiffMult,fiberLimit,
                    s,sHat,kappa_s,h,NewtonTol,withCollision,dHat2,kappaVec,mu,epsv2,fricIterAmt,
                    compNodeRange,muComp,staticSolve),stitchInfo,stitchRatio,k_stitch,rayleighAlpha,rayleighBeta);
        }
    }
'''
COMPLETION='''    if (PARAMETER::Get<bool>("CBA.garment_trace", false) && !CBA_Garment_Entry_JSON().empty()) {
        if constexpr (std::is_same<T,double>::value && dim==3 && !KL && !elasticIPC && !flow)
            CBA_Garment_Completion(X,Xn,DBC,DBCAlpha,DBCStiff,h);
    }
'''
OLD_EXCLUSIONS='''            for (const auto& stitchI : stitchInfo) {
                NNExclusion[stitchI[0]].insert(stitchI[1]);
                NNExclusion[stitchI[0]].insert(stitchI[2]);
                NNExclusion[stitchI[1]].insert(stitchI[0]);
                NNExclusion[stitchI[2]].insert(stitchI[0]);
            }'''


def transform(implicit,shell):
    def replace(text,old,new):
        if text.count(old)!=1:raise ValueError('ambiguous native hook anchor: '+old[:70])
        return text.replace(old,new)
    anchor='#include <FEM/Shell/CBA_OBSERVATION.h>'
    implicit=replace(implicit,anchor,anchor+'\n#include <FEM/Shell/CBA_GARMENT_TRACE.h>')
    implicit=replace(implicit,OLD_EXCLUSIONS,
        '            NNExclusion = CBA_Stitch_Collision_Exclusions(stitchInfo, stitchRatio);')
    anchor='    Eigen::setNbThreads(1);'
    implicit=replace(implicit,anchor,HOOK+anchor)
    anchor='    T rayleighBeta  = (T)0.001;'
    implicit=replace(implicit,anchor,anchor+ENTRY)
    anchor='            rayleighK0_cached = tmpK0;'
    implicit=replace(implicit,anchor,'''            if (PARAMETER::Get<bool>("CBA.garment_trace", false))
                CBA_Garment_Cache_Origin()=CBA_Integrator_Calls().load();
'''+anchor)
    implicit=replace(implicit,'    return PNIter;',COMPLETION+'    return PNIter;')
    anchor='    shell_m.def("CBA_Runtime_Snapshot", &CBA_Runtime_Snapshot);'
    shell=replace(shell,anchor,anchor+'\n    shell_m.def("CBA_Shell_Input", &CBA_Shell_Input);\n    shell_m.def("CBA_Input_Trace", &CBA_Input_Trace);\n    shell_m.def("CBA_Garment_Trace", &CBA_Garment_Trace);')
    return implicit,shell


def reviewed_headers(repository):
    repo=Path(repository).resolve()
    for name,sha in SOURCES.items():
        if file_digest(repo/name)!=sha:raise ValueError('native source differs: '+name)
    base=repo/'Library/FEM/Shell'
    implicit,shell=transform((base/'IMPLICIT_EULER.h').read_text(),(base/'DISCRETE_SHELL.h').read_text())
    headers={'IMPLICIT_EULER.h':implicit,'DISCRETE_SHELL.h':shell}
    for name in ('CBA_SHELL_STATE.h','CBA_GARMENT_TRACE.h','CBA_STITCH_COLLISION.h'):headers[name]=(ROOT/'native_patches'/name).read_text()
    return headers


def verify_reviewed_overlay(repository,source_hashes):
    repo=Path(repository).resolve()
    for name,content in reviewed_headers(repo).items():
        found=[Path(p) for p in source_hashes if Path(p).name==name and not str(p).startswith(str(repo)+'/')]
        if len(found)!=1 or found[0].read_text()!=content or file_digest(found[0])!=source_hashes[str(found[0])]:
            raise ValueError('garment build does not contain current reviewed seam policy/observer: '+name)


def prepare(repository,output):
    out=Path(output).absolute()
    if out.exists() or out!=out.resolve():raise ValueError('fresh canonical overlay required')
    headers=reviewed_headers(repository)
    dest=out/'FEM/Shell';dest.mkdir(parents=True)
    for name,content in headers.items():
        with (dest/name).open('x') as stream:stream.write(content)
    return {p.relative_to(out).as_posix():file_digest(p) for p in out.rglob('*.h')}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repository',required=True);p.add_argument('--output',required=True)
    a=p.parse_args();print(prepare(a.repository,a.output))
