// Read-only StiffGIPC port. No kernel, material, solver or precision changes.
// Include AFTER GIPC/device_TetraData definitions in the graphical thin driver.
#pragma once
#include <chrono>
#include <cstdlib>
#include <fstream>
#include <stdexcept>
#include <vector>
#include <nlohmann/json.hpp>
#include <cuda_runtime.h>

extern int total_Frames; // Native increment AFTER updateVelocities + device sync.

namespace cba_stiffgipc {
using Clock = std::chrono::steady_clock;
using Json = nlohmann::json;
inline bool enabled() {
    const char* value = std::getenv("CBA_STIFFGIPC_OBSERVE");
    return value && std::string(value) == "1";
}
inline void checked(cudaError_t status) {
    if(status != cudaSuccess)
        throw std::runtime_error("cuda_error:" + std::to_string(int(status)) + ":" + cudaGetErrorString(status));
}
inline double elapsed(Clock::time_point start) {
    return std::chrono::duration<double>(Clock::now()-start).count();
}
template<class T> std::vector<T> read(const T* device, size_t count) {
    if(count && !device) throw std::runtime_error("absent authoritative device buffer");
    if(count > 2000000) throw std::runtime_error("observer bounded array limit exceeded");
    std::vector<T> result(count);
    if(count) checked(cudaMemcpy(result.data(), device, count*sizeof(T), cudaMemcpyDeviceToHost));
    return result;
}
inline Json vectors(const std::vector<double3>& values) {
    Json result = Json::array();
    for(const auto& v: values) {
        if(!std::isfinite(v.x) || !std::isfinite(v.y) || !std::isfinite(v.z))
            throw std::runtime_error("nonfinite native vector");
        result.push_back({v.x,v.y,v.z});
    }
    return result;
}
inline void snapshot(const GIPC& ipc, const device_TetraData& data, int driver_step,
                     double solver_wall_seconds, double device_stream_seconds) {
    if(!enabled()) return;
    const char* output = std::getenv("CBA_OUTPUT_DIR");
    const char* run = std::getenv("CBA_RUN_ID");
    if(!output || !run) throw std::runtime_error("observer requires owner output and run identity");
    const auto start = Clock::now();
    static int previous = -1;
    static double previous_dt = 0.;
    if(driver_step != total_Frames || total_Frames != previous+1 || ipc.IPC_dt <= 0 ||
       (previous >= 0 && ipc.IPC_dt != previous_dt))
        throw std::runtime_error("native completed-step clock differs from driver or fixed dt contract");
    int device, driver, runtime;
    checked(cudaGetDevice(&device));
    checked(cudaDriverGetVersion(&driver));
    checked(cudaRuntimeGetVersion(&runtime));
    cudaDeviceProp properties;
    checked(cudaGetDeviceProperties(&properties, device));
    checked(cudaDeviceSynchronize());
    double sync_seconds = elapsed(start);
    auto read_start = Clock::now();
    // Read fresh authoritative pointers, not the renderer's host mirror.
    auto positions = read(ipc._vertexes, ipc.vertexNum);
    auto velocities = read(data.velocities, ipc.vertexNum);
    auto masses = read(data.masses, ipc.vertexNum);
    auto boundary = read(data.BoundaryType, ipc.vertexNum);
    auto gravity = read(data.apply_gravity, ipc.vertexNum);
    auto triangles = read(data.triangles, ipc.triangleNum);
    auto tetrahedra = read(data.tetrahedras, ipc.tetrahedraNum);
    auto target_indices = read(data.targetIndex, ipc.softNum);
    auto target_positions = read(data.targetVert, ipc.softNum);
    checked(cudaDeviceSynchronize());
    double readback_seconds = elapsed(read_start);
    Json tri = Json::array(), tet = Json::array();
    for(const auto& f: triangles) tri.push_back({f.x,f.y,f.z});
    for(const auto& c: tetrahedra) tet.push_back({c.x,c.y,c.z,c.w});
    for(double mass: masses) if(!std::isfinite(mass) || mass < 0)
        throw std::runtime_error("nonfinite or negative native mass");
    Json value = {
        {"schema_version","stiffgipc-device-snapshot-v1"}, {"run_id",run},
        {"native_completed_step",total_Frames}, {"driver_completed_step",driver_step},
        {"dt",ipc.IPC_dt}, {"time",total_Frames*ipc.IPC_dt},
        {"actual_backend","gpu"}, {"precision","double"},
        {"device",{{"ordinal",device},{"name",properties.name},{"driver_version",driver},
                    {"runtime_version",runtime},{"compute_capability",{properties.major,properties.minor}}}},
        {"snapshot",{{"owner","cuda_device"},{"source","GIPC._vertexes and device_TetraData buffers"},
                      {"generation",total_Frames},{"readback_generation",total_Frames},
                      {"completion","cudaDeviceSynchronize success then blocking fresh cudaMemcpy then sync"},
                      {"host_mirror_reused",false},{"readback_complete",true},
                      {"validity","immutable snapshot of this completed step only"}}},
        {"nodes",vectors(positions)}, {"velocities",vectors(velocities)}, {"masses",masses},
        {"boundary_types",boundary}, {"apply_gravity",gravity}, {"triangles",tri}, {"tetrahedra",tet},
        {"soft_target_indices",target_indices}, {"soft_target_positions",vectors(target_positions)},
        {"timing",{{"solver_wall_seconds",solver_wall_seconds},{"device_stream_seconds",device_stream_seconds},
                    {"observer_sync_seconds",sync_seconds},{"observer_readback_seconds",readback_seconds},
                    {"device_timing_scope","default-stream event span; includes stream idle/host gaps, NOT pure kernel sum"}}},
        {"limitations",{"single native scene global arrays; object/component mapping separately required",
                         "raw boundary types and soft targets are not automatically hard Dirichlet DOFs",
                         "no object-pair contact metric or convergence quality inferred"}}
    };
    auto export_start = Clock::now();
    std::ofstream stream(std::string(output)+"/device_snapshots.jsonl", std::ios::app);
    stream << value.dump() << '\n';
    stream.flush();
    if(!stream.good()) throw std::runtime_error("native snapshot export failed");
    std::ofstream times(std::string(output)+"/observer_export_times.jsonl", std::ios::app);
    times << Json({{"step",total_Frames},{"export_wall_seconds",elapsed(export_start)},
                   {"total_observer_seconds",elapsed(start)}}).dump() << '\n';
    times.flush();
    if(!times.good()) throw std::runtime_error("native timing export failed");
    previous = total_Frames;
    previous_dt = ipc.IPC_dt;
}
inline void advance(GIPC& ipc, device_TetraData& data, int next_step) {
    if(!enabled()) { ipc.IPC_Solver(data); return; }
    cudaEvent_t start, end;
    checked(cudaEventCreate(&start));
    checked(cudaEventCreate(&end));
    checked(cudaEventRecord(start));
    const auto wall = Clock::now();
    ipc.IPC_Solver(data);
    checked(cudaEventRecord(end));
    checked(cudaEventSynchronize(end));
    checked(cudaDeviceSynchronize());
    double solver_seconds = elapsed(wall);
    float milliseconds;
    checked(cudaEventElapsedTime(&milliseconds,start,end));
    checked(cudaEventDestroy(start));
    checked(cudaEventDestroy(end));
    snapshot(ipc,data,next_step,solver_seconds,double(milliseconds)/1000.);
}
} // namespace cba_stiffgipc
