#pragma once
// Read-only instrumentation for the source-bound double/3D/OIPC hinge path.
// This is an initial-state witness, NOT an arbitrary checkpoint serializer.
#include <atomic>
#include <pybind11/stl.h>
#include <Utils/PARAMETER.h>

namespace JGSL {
inline std::atomic<unsigned long long>& CBA_Integrator_Calls() {
    static std::atomic<unsigned long long> calls{0}; return calls;
}
inline std::string& CBA_Last_Input_JSON() { static std::string value; return value; }
template<class T, int n> py::list CBA_Vector(const VECTOR<T,n>& v) {
    py::list out; for (int i=0;i<n;++i) out.append(v[i]); return out;
}
template<class T, int n> py::list CBA_Matrix(const MATRIX<T,n>& v) {
    py::list out; for (int i=0;i<n;++i) for (int j=0;j<n;++j) out.append(v(i,j)); return out;
}
template<class T> py::list CBA_Array(const std::vector<T>& v) {
    py::list out; for(const auto& x:v) out.append(x); return out;
}
inline py::dict CBA_Shell_Input(
    MESH_NODE<double,3>& X, MESH_NODE_ATTR<double,3>& nodes,
    MESH_ELEM<2>& triangles, VECTOR_STORAGE<double,4>& DBC,
    MESH_ELEM_ATTR<double,2>& rest, FIXED_COROTATED<double,2>& material,
    CSR_MATRIX<double>& mass, const std::vector<double>& force,
    const std::map<std::pair<int,int>,int>& edge2tri,
    const std::vector<VECTOR<int,4>>& edges, const std::vector<VECTOR<double,3>>& edgeInfo,
    double offset, double bending, const VECTOR<double,4>& fiber,
    const VECTOR<double,3>& fiberLimit, const VECTOR<double,2>& s,
    const VECTOR<double,2>& sHat, const VECTOR<double,2>& kappa_s,
    double h, double tolerance, bool collision, double dhat2,
    const VECTOR<double,3>& kappa, double mu, double epsv2, int frictionIterations,
    const std::vector<int>& ranges, const std::vector<double>& muComponents, bool staticSolve) {
    py::dict out, p; py::list xs, ns, ts, cs, rs, ms, es, ei, em, matrix;
    X.Each([&](int id, auto data){xs.append(py::make_tuple(id,CBA_Vector(std::get<0>(data))));});
    nodes.Each([&](int id, auto data){
        auto& [x0,v,g,m]=data;
        // g is reset before accumulation; it is not an integration input.
        ns.append(py::make_tuple(id,CBA_Vector(x0),CBA_Vector(v),m));
    });
    triangles.Each([&](int id,auto data){ts.append(py::make_tuple(id,CBA_Vector(std::get<0>(data))));});
    DBC.Each([&](int id,auto data){cs.append(py::make_tuple(id,CBA_Vector(std::get<0>(data))));});
    rest.Each([&](int id,auto data){rs.append(py::make_tuple(id,CBA_Matrix(std::get<0>(data))));});
    // Hinge bending reads only P(0,0) of element zero, not the KL second form.
    out["hinge_stiffness"] = rest.size ? std::get<1>(rest.Get_Unchecked(0))(0,0) : 0.;
    material.Each([&](int id,auto data){
        auto& [F,vol,lambda,mu]=data;
        // F is unused by this membrane implementation; IB and X are read instead.
        ms.append(py::make_tuple(id,vol,lambda,mu));
    });
    for (auto& e:edges) es.append(CBA_Vector(e));
    for (auto& e:edgeInfo) ei.append(CBA_Vector(e));
    for (auto& e:edge2tri) em.append(py::make_tuple(e.first.first,e.first.second,e.second));
    auto& A=mass.Get_Matrix();
    for(int i=0;i<A.outerSize();++i)
        for(Eigen::SparseMatrix<double,Eigen::RowMajor>::InnerIterator it(A,i);it;++it)
            matrix.append(py::make_tuple(it.row(),it.col(),it.value()));
    p["offset"]=offset; p["bending"]=bending; p["fiber"]=CBA_Vector(fiber);
    p["fiber_limit"]=CBA_Vector(fiberLimit); p["s"]=CBA_Vector(s);
    p["s_hat"]=CBA_Vector(sHat); p["kappa_s"]=CBA_Vector(kappa_s);
    p["h"]=h; p["tolerance"]=tolerance; p["collision"]=collision; p["dhat2"]=dhat2;
    p["kappa"]=CBA_Vector(kappa); p["mu"]=mu; p["epsv2"]=epsv2;
    p["friction_iterations"]=frictionIterations; p["static_solve"]=staticSolve;
    p["terminate"]=PARAMETER::Get<bool>("Terminate",false);
    out["schema"]="cipc-fresh-shell-input-v1"; out["positions"]=xs; out["nodes"]=ns;
    out["triangles"]=ts; out["constraints"]=cs; out["rest_metric"]=rs; out["material"]=ms;
    out["mass_matrix"]=matrix; out["mass_shape"]=py::make_tuple(A.rows(),A.cols());
    out["force"]=CBA_Array(force); out["edge_to_triangle"]=em; out["edges"]=es; out["edge_info"]=ei;
    out["component_ranges"]=CBA_Array(ranges); out["mu_components"]=CBA_Array(muComponents); out["parameters"]=p;
    return out;
}
inline void CBA_Record_Input(const py::dict& value) {
    CBA_Last_Input_JSON()=py::module::import("json").attr("dumps")(value,
        py::arg("allow_nan")=false,py::arg("sort_keys")=true).cast<std::string>();
}
inline py::dict CBA_Input_Trace() {
    py::dict result;
    result["process_integrator_calls"]=CBA_Integrator_Calls().load();
    result["input_json"]=CBA_Last_Input_JSON();
    return result;
}
}
