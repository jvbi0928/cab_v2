// Small source-audited extension to existing JGSL storage. No solver or force
// replacement: only targets of already registered Dirichlet entries may change.
#include <Math/VECTOR.h>
#include <FEM/DATA_TYPE.h>
#include <pybind11/stl.h>
#include <array>
#include <cmath>
#include <set>
#include <stdexcept>
#include <vector>

namespace py = pybind11;
using DBC = JGSL::VECTOR_STORAGE<double, 4>;

class TargetDriver {
    DBC* dbc;
    std::vector<int> vertices, entries;
    int sequence = 0;
    double h = 0;
    void validate_membership() const {
        for (size_t i=0;i<vertices.size();++i) {
            if (entries[i]>=dbc->size || std::get<0>(dbc->Get_Unchecked(entries[i]))[0]!=vertices[i])
                throw std::runtime_error("registered native Dirichlet membership changed");
        }
    }
public:
    TargetDriver(DBC& storage, const std::vector<int>& ids):dbc(&storage),vertices(ids) {
        if (ids.empty() || std::set<int>(ids.begin(),ids.end()).size()!=ids.size())
            throw std::runtime_error("nonempty unique target-driver vertex IDs required");
        std::map<int,int> native;
        storage.Each([&](int id,auto data) {
            auto& [row]=data;
            int vertex=static_cast<int>(row[0]);
            if (vertex<0 || row[0]!=vertex || native.count(vertex))
                throw std::runtime_error("invalid native Dirichlet membership");
            native[vertex]=id;
        });
        for (int vertex:ids) {
            if (!native.count(vertex)) throw std::runtime_error("cannot drive an unconstrained vertex");
            entries.push_back(native.at(vertex));
        }
    }
    void apply(double dt,const std::vector<std::array<double,3>>& targets) {
        validate_membership();
        if (!std::isfinite(dt) || dt<=0 || targets.size()!=vertices.size())
            throw std::runtime_error("positive native step and exact target count required");
        for (auto& point:targets) for (double value:point)
            if (!std::isfinite(value)) throw std::runtime_error("nonfinite boundary target");
        // Validation is atomic: no partial update if a target is invalid.
        for (size_t i=0;i<vertices.size();++i) {
            auto& row=std::get<0>(dbc->Get_Unchecked(entries[i]));
            for (int k=0;k<3;++k) row[k+1]=targets[i][k];
        }
        ++sequence; h=dt;
    }
    py::dict snapshot() const {
        validate_membership(); py::dict result; py::list rows;
        for (size_t i=0;i<vertices.size();++i) {
            auto& row=std::get<0>(dbc->Get_Unchecked(entries[i]));
            rows.append(py::make_tuple(entries[i],row[0],row[1],row[2],row[3]));
        }
        result["schema"]="cipc-native-target-driver-v1";
        result["sequence"]=sequence; result["h"]=h;
        result["constraints"]=rows;
        return result;
    }
};

PYBIND11_MODULE(CBA_TARGETS,m) {
    py::module::import("JGSL");
    py::class_<TargetDriver>(m,"TargetDriver")
        .def(py::init<DBC&,const std::vector<int>&>(),py::keep_alive<1,2>())
        .def("apply",&TargetDriver::apply).def("snapshot",&TargetDriver::snapshot);
}
