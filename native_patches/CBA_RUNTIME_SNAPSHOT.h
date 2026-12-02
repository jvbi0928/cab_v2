#pragma once
// Exports existing state. No force/contact recomputation or parameter updates.
namespace JGSL {
inline py::dict CBA_Runtime_Snapshot(
    MESH_NODE<double, 3>& X, MESH_NODE_ATTR<double, 3>& nodeAttr,
    VECTOR_STORAGE<double, 4>& DBC, DBC_MOTION<double, 3>& motion,
    MESH_ELEM<2>& triangles, MESH_ELEM<3>& tetrahedra,
    FIXED_COROTATED<double, 2>& shellMaterial, FIXED_COROTATED<double, 3>& volumeMaterial,
    const std::vector<double>& bodyForce) {
    if (!PARAMETER::Get<bool>("CBA.observe", false))
        throw std::runtime_error("CBA observation was not enabled");
    py::dict result;
    py::list nodes, constraints, motions, shells, volumes, shellParams, volumeParams;
    X.Join(nodeAttr).Each([&](int id, auto data) {
        auto& [x, x0, v, g, m] = data;
        py::dict row;
        row["id"] = id;
        row["position"] = py::make_tuple(x[0], x[1], x[2]);
        row["velocity"] = py::make_tuple(v[0], v[1], v[2]);
        row["mass"] = m;
        if (bodyForce.size() == X.size * 3)
            row["body_force"] = py::make_tuple(bodyForce[id*3], bodyForce[id*3+1], bodyForce[id*3+2]);
        nodes.append(row);
    });
    DBC.Each([&](int id, auto data) {
        auto& [c] = data;
        constraints.append(py::make_tuple(id, c[0], c[1], c[2], c[3]));
    });
    motion.Each([&](int id, auto data) {
        auto& [range, velocity, center, axis, omega] = data;
        motions.append(py::make_tuple(range[0], range[1], velocity[0], velocity[1], velocity[2], omega));
    });
    triangles.Each([&](int id, auto data) {
        auto& [v] = data; shells.append(py::make_tuple(id, v[0], v[1], v[2]));
    });
    tetrahedra.Each([&](int id, auto data) {
        auto& [v] = data; volumes.append(py::make_tuple(id, v[0], v[1], v[2], v[3]));
    });
    shellMaterial.Each([&](int id, auto data) {
        auto& [F, vol, lambda, mu] = data; shellParams.append(py::make_tuple(id, vol, lambda, mu));
    });
    volumeMaterial.Each([&](int id, auto data) {
        auto& [F, vol, lambda, mu] = data; volumeParams.append(py::make_tuple(id, vol, lambda, mu));
    });
    result["node_count"] = X.size; result["node_attribute_count"] = nodeAttr.size;
    result["nodes"] = nodes; result["constraints"] = constraints; result["constraint_motions"] = motions;
    result["triangles"] = shells; result["tetrahedra"] = volumes;
    result["shell_material"] = shellParams; result["volume_material"] = volumeParams;
    const auto& last = CBA_Last_Step();
    py::dict step;
    step["available"] = last.available; step["sequence"] = last.sequence;
    if (last.available) {
        step["h"] = last.h; step["residual"] = last.residual; step["tolerance"] = last.tolerance;
        step["iterations"] = last.iterations; step["converged"] = last.converged;
        step["collision_enabled"] = last.collision_enabled; step["mu"] = last.mu;
        step["thickness"] = last.thickness; step["dhat2"] = last.dhat2;
        py::list stencils;
        for (const auto& c : last.stencils) stencils.append(py::make_tuple(c[0], c[1], c[2], c[3]));
        step["stencils"] = stencils;
    }
    result["step"] = step;
    return result;
}
}
