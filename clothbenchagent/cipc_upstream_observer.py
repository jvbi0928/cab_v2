"""Auditable additive observation overlay over verified upstream numerical code.

The patch is an installation mechanism, not a scene or driver generator.
Removing the marked additions must recover the original headers byte for byte.
Extra headers only serialize existing data; they never replace solver equations.
Admission additionally requires a separately pinned build and real parity runs.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PORT_ID = 'cipc-upstream-readonly-shell-state-v1'
BEGIN = '// CBA_READ_ONLY_BEGIN\n'
END = '// CBA_READ_ONLY_END\n'

ENTRY = '''    ++CBA_Integrator_Calls();
    if (PARAMETER::Get<bool>("CBA.observe", false)) {
        CBA_Last_Input_JSON().clear();
        if constexpr (std::is_same<T,double>::value && dim==3 && !KL && !elasticIPC && !flow) {
            bool cbaFixedVolume = false;
            if (PARAMETER::Get<bool>("CBA.observe_fixed_volumes", false) && tet.size &&
                tetAttr.size == tet.size && tetElasticityAttr.size == tet.size) {
                std::vector<bool> cbaFixed(X.size, false);
                DBC.Each([&](int, auto data) {
                    const auto& c = std::get<0>(data);
                    int v = (int)c[0];
                    if (v >= 0 && v < X.size && c[0] == v) cbaFixed[v] = true;
                });
                cbaFixedVolume = true;
                tet.Each([&](int, auto data) {
                    const auto& cell = std::get<0>(data);
                    for (int k=0; k<4; ++k)
                        if (cell[k] < 0 || cell[k] >= X.size || !cbaFixed[cell[k]]) cbaFixedVolume = false;
                });
            }
            if (seg.empty() && ((!tet.size && !tetAttr.size && !tetElasticityAttr.size) || cbaFixedVolume) &&
                rod.empty() && rodInfo.empty() && rodHinge.empty() && rodHingeInfo.empty() &&
                stitchInfo.empty() && stitchRatio.empty() && particle.empty() && !staticSolve)
                CBA_Record_Input(CBA_Shell_Input(X,nodeAttr,Elem,DBC,elemAttr,elasticityAttr,M,b,
                    edge2tri,edgeStencil,edgeInfo,thickness,bendingStiffMult,fiberStiffMult,fiberLimit,
                    s,sHat,kappa_s,h,NewtonTol,withCollision,dHat2,kappaVec,mu,epsv2,fricIterAmt,
                    compNodeRange,muComp,staticSolve));
        }
    }
'''
COMPLETION = '''    CBA_Capture_Step<T, dim>(constraintSet, h, L2Norm, NewtonTol, PNIter,
        resRecord.size() >= 3 && L2Norm <= NewtonTol,
        withCollision, mu, thickness, dHat2);
'''
BINDINGS = '''    shell_m.def("CBA_Runtime_Snapshot", &CBA_Runtime_Snapshot);
    shell_m.def("CBA_Reset_Observation", []() { CBA_Last_Step() = CBA_STEP_OBSERVATION(); });
    shell_m.def("CBA_Shell_Input", &CBA_Shell_Input);
    shell_m.def("CBA_Input_Trace", &CBA_Input_Trace);
'''
VECTOR_READ = '''
        .def("__len__", [](const VECTOR<int, 4>&) { return 4; })
        .def("__getitem__", [](const VECTOR<int, 4>& value, py::ssize_t index) {
            if (index < 0) index += 4;
            if (index < 0 || index >= 4) throw py::index_error("Vector4i index out of range");
            return value[(int)index];
        })
'''


def strip_additions(text):
    return re.sub(re.escape(BEGIN)+r'.*?'+re.escape(END), '', text, flags=re.S)


def _insert(text, anchor, content):
    if text.count(anchor) != 1:
        raise ValueError('upstream observer anchor is missing/ambiguous: '+anchor)
    return text.replace(anchor, BEGIN+content+END+anchor)


def overlay_contents(repository):
    """Pure, reproducible transformation; callers verify the upstream inventory."""
    repo = Path(repository)
    names = ('FEM/Shell/IMPLICIT_EULER.h','FEM/Shell/DISCRETE_SHELL.h','Math/VECTOR.h')
    originals = {name:(repo/'Library'/name).read_text() for name in names}
    if any(BEGIN in s or 'CBA_' in s for s in originals.values()):
        raise ValueError('observer base must be pristine upstream, not an old instrumented tree')
    result = dict(originals)
    ie = names[0]
    result[ie] = _insert(result[ie], '#include <deque>',
        '#include <FEM/Shell/CBA_UPSTREAM_OBSERVATION.h>\n#include <FEM/Shell/CBA_SHELL_STATE.h>\n')
    result[ie] = _insert(result[ie], '    Eigen::setNbThreads(1);', ENTRY)
    result[ie] = _insert(result[ie], '    return PNIter;', COMPLETION)
    shell = names[1]
    result[shell] = _insert(result[shell], 'namespace JGSL {', '#include <FEM/Shell/CBA_RUNTIME_SNAPSHOT.h>\n')
    # Binding declarations are additive, not substitutions of native functions.
    result[shell] = _insert(result[shell], '    shell_m.def("Add_Shell"', BINDINGS)
    vector = names[2]
    anchor = '.def(py::init<int, int, int, int>());'
    if result[vector].count(anchor) != 1:
        raise ValueError('ambiguous upstream Vector4i binding')
    # Place markers after the expression, before its semicolon. Strip recovers
    # the exact original (including whitespace); only read-only access is added.
    result[vector] = result[vector].replace(anchor, anchor[:-1]+BEGIN+VECTOR_READ+END+';')
    for name in names:
        if strip_additions(result[name]) != originals[name]:
            raise ValueError('non-additive observer modification: '+name)
    for name in ('CBA_UPSTREAM_OBSERVATION.h','CBA_RUNTIME_SNAPSHOT.h','CBA_SHELL_STATE.h'):
        result['FEM/Shell/'+name] = (ROOT/'native_patches'/name).read_text()
    return result


def prepare(repository, output):
    from .cipc_solver_policy import verify_installation
    from .contracts.scene_package import file_digest
    upstream = verify_installation()
    if Path(repository).resolve() != Path(upstream['repository']):
        raise ValueError('use the verified upstream installation as the observer base')
    output = Path(output).absolute()
    if output != output.resolve() or output.exists():
        raise ValueError('fresh nonredirected overlay directory required')
    for name, content in overlay_contents(repository).items():
        path = output/name
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('x') as stream: stream.write(content)
    return {p.relative_to(output).as_posix():file_digest(p) for p in output.rglob('*.h')}
