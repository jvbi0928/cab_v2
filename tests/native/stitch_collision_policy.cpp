#include "CBA_STITCH_COLLISION.h"
#include <array>
#include <cassert>
#include <limits>
using Nodes=std::vector<std::array<int,3>>;
using Ratios=std::vector<double>;
int main() {
    auto zero=JGSL::CBA_Stitch_Collision_Exclusions(Nodes{{0,1,2}},Ratios{0});
    assert(zero.at(0)==std::set<int>{1} && zero.at(1)==std::set<int>{0});
    assert(zero.find(2)==zero.end());
    auto one=JGSL::CBA_Stitch_Collision_Exclusions(Nodes{{0,1,2}},Ratios{1});
    assert(one.at(0)==std::set<int>{2} && one.find(1)==one.end());
    auto fraction=JGSL::CBA_Stitch_Collision_Exclusions(Nodes{{0,1,2}},Ratios{.5});
    assert(fraction.at(0)==(std::set<int>{1,2}));
    auto near=JGSL::CBA_Stitch_Collision_Exclusions(Nodes{{0,1,2}},Ratios{1e-16});
    assert(near.at(0)==fraction.at(0)); // no epsilon snapping
    auto corner=JGSL::CBA_Stitch_Collision_Exclusions(Nodes{{0,1,2},{1,3,4}},Ratios{0,0});
    assert(corner.at(0)==std::set<int>{1}); // no transitive blanket exclusions
    auto actual=JGSL::CBA_Stitch_Collision_Exclusions(Nodes{{8903,6120,6121}},Ratios{0});
    assert(actual.at(8903).count(6120)==1 && actual.at(8903).count(6121)==0);
    for (double t: {-1.,2.,std::numeric_limits<double>::quiet_NaN()}) {
        bool failed=false;
        try { JGSL::CBA_Stitch_Collision_Exclusions(Nodes{{0,1,2}},Ratios{t}); }
        catch (const std::runtime_error&) { failed=true; }
        assert(failed);
    }
    bool failed=false;
    try { JGSL::CBA_Stitch_Collision_Exclusions(Nodes{{0,1,2}},Ratios{}); }
    catch (const std::runtime_error&) { failed=true; }
    assert(failed);
}
