#pragma once
// Read-only completion evidence for the unmodified upstream IE solve.
// Counters describe actual entry/completion, not requested output frames.
#include <Utils/PARAMETER.h>
#include <array>
#include <vector>

namespace JGSL {
struct CBA_STEP_OBSERVATION {
    int sequence = 0;
    bool available = false, collision_enabled = false, converged = false;
    double h = 0, residual = 0, tolerance = 0, mu = 0, thickness = 0, dhat2 = 0;
    int iterations = 0;
    std::vector<std::array<int, 4>> stencils;
};
inline CBA_STEP_OBSERVATION& CBA_Last_Step() {
    static thread_local CBA_STEP_OBSERVATION record;
    return record;
}
template<class T, int dim>
void CBA_Capture_Step(const std::vector<VECTOR<int, dim + 1>>& constraints,
                     T h, T residual, T tolerance, int iterations, bool converged,
                     bool collision_enabled, T mu, T thickness, T dhat2) {
    if (!PARAMETER::Get<bool>("CBA.observe", false)) return;
    if constexpr (dim == 3) {
        auto& record = CBA_Last_Step();
        ++record.sequence;
        record.available = true;
        record.collision_enabled = collision_enabled;
        record.converged = converged;
        record.h = h; record.residual = residual; record.tolerance = tolerance;
        record.iterations = iterations; record.mu = mu;
        record.thickness = thickness; record.dhat2 = dhat2;
        record.stencils.clear();
        for (const auto& c : constraints)
            record.stencils.push_back({c[0], c[1], c[2], c[3]});
    }
}
}
