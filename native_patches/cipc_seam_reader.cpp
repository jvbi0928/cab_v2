// Read-only seam storage bridge. No solver equations, state or index changes.
#include <Math/VECTOR.h>
#include <cmath>
#include <stdexcept>
namespace py = pybind11;

PYBIND11_MODULE(CBA_SEAMS, m) {
    py::module::import("JGSL");
    m.def("snapshot", [](py::object ids, py::object ratios) {
        if (py::len(ids) != py::len(ratios))
            throw std::runtime_error("native seam/ratio counts differ");
        py::list rows;
        for (py::ssize_t i=0;i<py::len(ids);++i) {
            py::object item=ids.attr("__getitem__")(i);
            const auto& v=item.cast<const JGSL::VECTOR<int,3>&>();
            double t=ratios.attr("__getitem__")(i).cast<double>();
            if (!std::isfinite(t) || t<0 || t>1)
                throw std::runtime_error("invalid native stitch interpolation");
            rows.append(py::make_tuple(v[0],v[1],v[2],t));
        }
        return rows;
    });
}
