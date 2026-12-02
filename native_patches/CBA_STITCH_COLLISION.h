#pragma once
// Topological seam-neighbour exclusions, not a distance-based collision waiver.
// Endpoint constraints must not exclude the zero-weight edge endpoint.
#include <cmath>
#include <map>
#include <set>
#include <stdexcept>
#include <vector>

namespace JGSL {
inline const char* CBA_Stitch_Collision_Policy() { return "weighted-seam-endpoints-v1"; }

template<class Nodes, class Ratios>
std::map<int, std::set<int>> CBA_Stitch_Collision_Exclusions(
    const Nodes& nodes, const Ratios& ratios) {
    if (nodes.size()!=ratios.size()) throw std::runtime_error("seam collision: mismatched counts");
    std::map<int, std::set<int>> result;
    for (size_t i=0;i<nodes.size();++i) {
        const int a=nodes[i][0], b=nodes[i][1], c=nodes[i][2];
        const double t=static_cast<double>(ratios[i]);
        if (a<0 || b<0 || c<0 || a==b || a==c || b==c || !std::isfinite(t) || t<0 || t>1)
            throw std::runtime_error("seam collision: invalid constraint");
        // Exact native interpolation weights: no tolerance-based snapping.
        if (t<1) { result[a].insert(b); result[b].insert(a); }
        if (t>0) { result[a].insert(c); result[c].insert(a); }
    }
    return result;
}
}
