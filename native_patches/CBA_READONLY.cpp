// Passive storage reader for objects owned by the pristine JGSL binary.
// No integrator, force, contact, initialization, or parameter setter is bound.
// These are call-boundary snapshots, NOT native integrator-entry witnesses.
#include <Eigen/Eigen>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>
#include <Math/VECTOR.h>
#include <FEM/DATA_TYPE.h>
#include <Math/CSR_MATRIX.h>
#include <Utils/STDCONTAINER.h>

namespace py = pybind11;
namespace CBAReadOnly {
using namespace JGSL;

template<class T, int n> py::list vector(const VECTOR<T,n>& value) {
    py::list out;
    for (int k=0;k<n;++k) out.append(value[k]);
    return out;
}
template<class T, int n> py::list matrix(const MATRIX<T,n>& value) {
    py::list out;
    for (int i=0;i<n;++i) for (int j=0;j<n;++j) out.append(value(i,j));
    return out;
}
template<class Storage, class Function>
py::list rows(py::handle obj, Function read) {
    // The native storage's Each is not const-qualified, but our lambda only
    // copies values into Python objects. No references escape to the caller.
    auto& storage = obj.cast<Storage&>();
    py::list out;
    storage.Each([&](int id, auto data) { out.append(read(id, data)); });
    return out;
}
template<int n> py::list topology(py::handle value) {
    return rows<MESH_ELEM<n-1>>(value, [](int id, auto data) {
        return py::make_tuple(id, vector(std::get<0>(data)));
    });
}
template<int n> py::list material(py::handle value) {
    using Storage = BASE_STORAGE<MATRIX<double,n>,double,double,double>;
    return rows<Storage>(value, [](int id, auto data) {
        // F is a solver scratch value. Do not read uninitialized scratch data.
        return py::make_tuple(id, std::get<1>(data), std::get<2>(data), std::get<3>(data));
    });
}
template<int n> py::list rest(py::handle value) {
    return rows<MESH_ELEM_ATTR<double,n>>(value, [](int id, auto data) {
        // Only the inverse rest basis is defined for both volume and shell.
        return py::make_tuple(id, matrix(std::get<0>(data)));
    });
}
template<int n> py::list vectors(py::handle value) {
    const auto& source = value.cast<const std::vector<VECTOR<int,n>>&>();
    py::list out;
    for (const auto& row: source) out.append(vector(row));
    return out;
}
template<class T> py::list scalars(py::handle value) {
    const auto& source = value.cast<const std::vector<T>&>();
    py::list out;
    for (const auto& entry: source) out.append(entry);
    return out;
}
py::dict snapshot(py::object sim) {
    py::dict out;
    out["schema_version"] = "cipc-passive-storage-v1";
    out["origin"] = "native_storage_at_caller_boundary_not_consumed_input_trace";
    out["positions"] = rows<MESH_NODE<double,3>>(sim.attr("X"), [](int id, auto data) {
        return py::make_tuple(id, vector(std::get<0>(data)));
    });
    out["nodes"] = rows<MESH_NODE_ATTR<double,3>>(sim.attr("nodeAttr"), [](int id, auto data) {
        return py::make_tuple(id, vector(std::get<0>(data)), vector(std::get<1>(data)), std::get<3>(data));
    });
    out["triangles"] = topology<3>(sim.attr("Elem"));
    out["tetrahedra"] = topology<4>(sim.attr("tet"));
    out["constraints"] = rows<VECTOR_STORAGE<double,4>>(sim.attr("DBC"), [](int id, auto data) {
        return py::make_tuple(id, vector(std::get<0>(data)));
    });
    using Motions = BASE_STORAGE<VECTOR<int,2>,VECTOR<double,3>,VECTOR<double,3>,VECTOR<double,3>,double>;
    out["constraint_motions"] = rows<Motions>(sim.attr("DBCMotion"), [](int id, auto data) {
        return py::make_tuple(id, vector(std::get<0>(data)), vector(std::get<1>(data)),
            vector(std::get<2>(data)), vector(std::get<3>(data)), std::get<4>(data));
    });
    out["shell_rest"] = rest<2>(sim.attr("elemAttr"));
    out["volume_rest"] = rest<3>(sim.attr("tetAttr"));
    out["shell_material"] = material<2>(sim.attr("elasticity"));
    out["volume_material"] = material<3>(sim.attr("tetElasticity"));
    auto& shellRest = sim.attr("elemAttr").cast<MESH_ELEM_ATTR<double,2>&>();
    out["hinge_stiffness"] = shellRest.size ? std::get<1>(shellRest.Get_Unchecked_Const(0))(0,0) : 0.;
    const auto& mass = sim.attr("massMatrix").cast<CSR_MATRIX<double>&>().Get_Matrix();
    py::list entries;
    for (int i=0;i<mass.outerSize();++i)
        for (Eigen::SparseMatrix<double,Eigen::RowMajor>::InnerIterator it(mass,i);it;++it)
            entries.append(py::make_tuple(it.row(),it.col(),it.value()));
    out["mass_matrix"] = entries;
    out["mass_shape"] = py::make_tuple(mass.rows(),mass.cols());
    out["body_force"] = scalars<double>(sim.attr("bodyForce"));
    out["component_ranges"] = scalars<int>(sim.attr("compNodeRange"));
    out["mu_components"] = scalars<double>(sim.attr("muComp"));
    out["edges"] = vectors<4>(sim.attr("edgeStencil"));
    out["stitches"] = vectors<3>(sim.attr("stitchInfo"));
    out["stitch_ratio"] = scalars<double>(sim.attr("stitchRatio"));
    // Python Driver fields are identified separately from native arrays. They
    // must never be presented as values witnessed inside the C++ integrator.
    py::dict driver;
    for (const char* name: {"t", "dt", "PNIterCount", "PNTol", "withCollision", "staticSolve",
                           "elasticIPC", "flow", "split", "zeroVel", "bendingStiffMult", "thickness",
                           "dHat2", "mu", "epsv2", "fricIterAmt", "k_stitch", "withVol"})
        driver[name] = sim.attr(name);
    driver["gravity"] = vector(sim.attr("gravity").cast<VECTOR<double,3>>());
    driver["strain_limit"] = vector(sim.attr("s").cast<VECTOR<double,2>>());
    driver["strain_threshold"] = vector(sim.attr("sHat").cast<VECTOR<double,2>>());
    driver["strain_stiffness"] = vector(sim.attr("kappa_s").cast<VECTOR<double,2>>());
    driver["barrier_stiffness"] = vector(sim.attr("kappa").cast<VECTOR<double,3>>());
    out["driver_fields"] = driver;
    return out;
}
}

PYBIND11_MODULE(CBAReadOnly, m) {
    m.doc() = "Passive copies of native storage; no solver code, step hooks or setters.";
    m.def("snapshot", &CBAReadOnly::snapshot);
}
