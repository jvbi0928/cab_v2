#pragma once
// Read-only witness; the separate seam-collision policy is explicitly recorded.
#include <FEM/Shell/CBA_SHELL_STATE.h>
#include <FEM/Shell/CBA_STITCH_COLLISION.h>
#include <cmath>

namespace JGSL {
inline std::string& CBA_Garment_Entry_JSON() { static std::string v; return v; }
inline std::string& CBA_Garment_Completion_JSON() { static std::string v; return v; }
inline unsigned long long& CBA_Garment_Cache_Origin() { static unsigned long long v=0; return v; }
inline std::string CBA_Garment_JSON(const py::dict& value) {
    return py::module::import("json").attr("dumps")(value,
        py::arg("allow_nan")=false,py::arg("sort_keys")=true).cast<std::string>();
}
inline void CBA_Garment_Entry(py::dict shell,
    const std::vector<VECTOR<int,3>>& seams,const std::vector<double>& ratios,
    double stiffness,double rayleighAlpha,double rayleighBeta) {
    if (seams.size()!=ratios.size()) throw std::runtime_error("garment witness: mismatched seam storage");
    py::dict out;py::list rows;
    for(size_t i=0;i<seams.size();++i)
        rows.append(py::make_tuple(seams[i][0],seams[i][1],seams[i][2],ratios[i]));
    out["schema"]="cipc-sewn-shell-integrator-entry-v1";
    out["sequence"]=CBA_Integrator_Calls().load();out["shell"]=shell;
    out["stitches"]=rows;out["seam_stiffness"]=stiffness;
    out["seam_collision_policy"]=CBA_Stitch_Collision_Policy();
    out["rayleigh_alpha"]=rayleighAlpha;out["rayleigh_beta"]=rayleighBeta;
    CBA_Garment_Entry_JSON()=CBA_Garment_JSON(out);
}
inline void CBA_Garment_Completion(MESH_NODE<double,3>& X,MESH_NODE<double,3>& Xn,
    VECTOR_STORAGE<double,4>& DBC,double dbcAlpha,double dbcStiff,double h) {
    py::dict out;double error2=0,requested2=0,maxError=0;
    DBC.Each([&](int id,auto data){
        const auto& c=std::get<0>(data);int i=static_cast<int>(c[0]);
        const auto& x=std::get<0>(X.Get_Unchecked(i));const auto& old=std::get<0>(Xn.Get_Unchecked(i));
        for(int j=0;j<3;++j) {
            double e=x[j]-c[j+1],d=c[j+1]-old[j];
            error2+=e*e;requested2+=d*d;maxError=std::max(maxError,std::abs(e));
        }
    });
    out["sequence"]=CBA_Integrator_Calls().load();out["h"]=h;
    out["initial_dbc_alpha"]=dbcAlpha;out["final_dbc_penalty_stiffness"]=dbcStiff;
    out["target_error_squared_m2"]=error2;out["requested_displacement_squared_m2"]=requested2;
    out["body_max_coordinate_error_m"]=maxError;
    out["target_relative_error"]=requested2>0?std::sqrt(error2/requested2):0.;
    out["rayleigh_cache_origin_sequence"]=CBA_Garment_Cache_Origin();
    CBA_Garment_Completion_JSON()=CBA_Garment_JSON(out);
}
inline py::dict CBA_Garment_Trace() {
    py::dict out;out["process_integrator_calls"]=CBA_Integrator_Calls().load();
    out["entry_json"]=CBA_Garment_Entry_JSON();out["completion_json"]=CBA_Garment_Completion_JSON();
    return out;
}
}
