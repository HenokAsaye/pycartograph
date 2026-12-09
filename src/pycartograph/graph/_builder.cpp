// Native graph builder. A faithful port of pycartograph.graph.builder, kept
// byte-for-byte compatible with the pure-Python path: same node order, same id
// disambiguation, same tightest-container rule, same error messages. The Python
// wrapper reassembles dataclasses from the primitive tuples returned here.

#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <algorithm>
#include <map>
#include <stdexcept>
#include <string>
#include <tuple>
#include <unordered_set>
#include <vector>

namespace py = pybind11;

namespace {

// Raised for any condition builder.py reports as GraphError. Translated to the
// Python GraphError class at the module boundary (see the translator below).
struct BuildError : std::runtime_error {
    using std::runtime_error::runtime_error;
};

struct Def {
    std::string module_name;
    std::string kind;
    std::string name;
    std::string qualified_name;
    std::string path;
    long start_line;
    long start_col;
    long end_line;
    long end_col;
    bool has_parent;
    std::string parent;
    bool is_async;
    bool is_entrypoint;
    std::string signature;
    std::string doc;
};

struct Node {
    std::string id;
    std::string kind;
    std::string name;
    std::string qualified_name;
    std::string path;
    long start_line;
    long start_col;
    long end_line;
    long end_col;
    bool is_async;
    bool is_entrypoint;
    std::string signature;
    std::string doc;
};

struct Ref {
    std::string qualified_name;
    std::string path;
    long start_line;
    long start_col;
};

using IndexKey = std::tuple<std::string, std::string, long, long>;
using HolderKey = std::pair<std::string, std::string>;

std::string edge_kind(const std::string& kind) {
    if (kind == "import") return "IMPORTS";
    if (kind == "call") return "CALLS";
    if (kind == "inherits") return "INHERITS";
    throw BuildError("unknown resolution kind: " + kind);
}

std::string symbol_for(const Def& def) {
    if (def.kind == "module") return def.module_name;
    const std::string prefix = def.module_name + ".";
    if (def.qualified_name.rfind(prefix, 0) == 0) {
        return def.qualified_name.substr(prefix.size());
    }
    return def.qualified_name;
}

Def read_def(const py::handle& row) {
    auto t = row.cast<py::tuple>();
    Def d;
    d.module_name = t[0].cast<std::string>();
    d.kind = t[1].cast<std::string>();
    d.name = t[2].cast<std::string>();
    d.qualified_name = t[3].cast<std::string>();
    d.path = t[4].cast<std::string>();
    d.start_line = t[5].cast<long>();
    d.start_col = t[6].cast<long>();
    d.end_line = t[7].cast<long>();
    d.end_col = t[8].cast<long>();
    d.has_parent = t[9].cast<bool>();
    d.parent = t[10].cast<std::string>();
    d.is_async = t[11].cast<bool>();
    d.is_entrypoint = t[12].cast<bool>();
    d.signature = t[13].cast<std::string>();
    d.doc = t[14].cast<std::string>();
    return d;
}

Ref read_ref(const py::handle& row) {
    auto t = row.cast<py::tuple>();
    return Ref{
        t[0].cast<std::string>(),
        t[1].cast<std::string>(),
        t[2].cast<long>(),
        t[3].cast<long>(),
    };
}

bool covers(const Node& node, const Def& def) {
    if (std::make_pair(node.start_line, node.start_col) >
        std::make_pair(def.start_line, def.start_col)) {
        return false;
    }
    return std::make_pair(node.end_line, node.end_col) >=
           std::make_pair(def.end_line, def.end_col);
}

// Strictly tighter in the same sense as builder._tightness: latest start wins,
// then earliest end. Mirrors Python max(), where the first maximum is kept.
bool tighter(const Node& a, const Node& b) {
    auto as = std::make_pair(a.start_line, a.start_col);
    auto bs = std::make_pair(b.start_line, b.start_col);
    if (as != bs) return as > bs;
    return std::make_pair(a.end_line, a.end_col) < std::make_pair(b.end_line, b.end_col);
}

py::tuple node_tuple(const Node& n) {
    return py::make_tuple(n.id, n.kind, n.name, n.qualified_name, n.path, n.start_line,
                          n.start_col, n.end_line, n.end_col, n.is_async, n.is_entrypoint,
                          n.signature, n.doc);
}

py::object build(const py::list& def_rows, const py::list& resolution_rows) {
    std::vector<Def> defs;
    defs.reserve(def_rows.size());
    for (const auto& row : def_rows) defs.push_back(read_def(row));

    std::vector<size_t> order(defs.size());
    for (size_t i = 0; i < order.size(); ++i) order[i] = i;
    std::stable_sort(order.begin(), order.end(), [&](size_t a, size_t b) {
        const Def& x = defs[a];
        const Def& y = defs[b];
        return std::tie(x.path, x.start_line, x.start_col, x.qualified_name) <
               std::tie(y.path, y.start_line, y.start_col, y.qualified_name);
    });

    std::vector<Node> nodes;
    nodes.reserve(defs.size());
    std::unordered_set<std::string> used;
    std::map<IndexKey, size_t> index;
    for (size_t pos : order) {
        const Def& def = defs[pos];
        const std::string symbol = symbol_for(def);
        const std::string bare = def.module_name + "::" + def.kind + "::" + symbol;
        std::string id = bare;
        if (used.count(id)) {
            id = bare + "@" + std::to_string(def.start_line) + ":" + std::to_string(def.start_col);
        }
        if (used.count(id)) {
            id = bare + "@" + def.path + ":" + std::to_string(def.start_line) + ":" +
                 std::to_string(def.start_col);
        }
        if (used.count(id)) throw BuildError("duplicate node id: " + id);
        used.insert(id);

        Node node{id,
                  def.kind,
                  def.name,
                  def.qualified_name,
                  def.path,
                  def.start_line,
                  def.start_col,
                  def.end_line,
                  def.end_col,
                  def.is_async,
                  def.is_entrypoint,
                  def.signature,
                  def.doc};
        index.emplace(IndexKey(def.path, def.qualified_name, def.start_line, def.start_col),
                      nodes.size());
        nodes.push_back(std::move(node));
    }

    std::map<HolderKey, std::vector<size_t>> holders;
    for (size_t i = 0; i < nodes.size(); ++i) {
        holders[HolderKey(nodes[i].qualified_name, nodes[i].path)].push_back(i);
    }

    py::list edges;

    // CONTAINS edges follow sorted definition order.
    for (size_t slot = 0; slot < order.size(); ++slot) {
        const Def& def = defs[order[slot]];
        if (!def.has_parent) continue;
        const Node& child = nodes[slot];

        const auto it = holders.find(HolderKey(def.parent, def.path));
        std::vector<size_t> matches;
        if (it != holders.end()) {
            for (size_t idx : it->second) {
                if (covers(nodes[idx], def)) matches.push_back(idx);
            }
        }
        if (matches.empty()) {
            throw BuildError("no container for " + def.qualified_name + " at " + def.path + ":" +
                             std::to_string(def.start_line));
        }
        size_t best = matches[0];
        for (size_t k = 1; k < matches.size(); ++k) {
            if (tighter(nodes[matches[k]], nodes[best])) best = matches[k];
        }
        int tied = 0;
        for (size_t idx : matches) {
            const Node& c = nodes[idx];
            if (c.start_line == nodes[best].start_line && c.start_col == nodes[best].start_col &&
                c.end_line == nodes[best].end_line && c.end_col == nodes[best].end_col) {
                ++tied;
            }
        }
        if (tied > 1) {
            throw BuildError("several containers for " + def.qualified_name + " at " + def.path +
                             ":" + std::to_string(def.start_line));
        }
        edges.append(py::make_tuple("CONTAINS", nodes[best].id, child.id, py::tuple(),
                                    child.path, child.start_line, "syntax", "resolved", ""));
    }

    // Resolution edges keep the order they were given.
    for (const auto& row : resolution_rows) {
        auto t = row.cast<py::tuple>();
        const std::string kind = t[0].cast<std::string>();
        const std::string state = t[1].cast<std::string>();
        const std::string method = t[2].cast<std::string>();
        const std::string ev_path = t[3].cast<std::string>();
        const long ev_line = t[4].cast<long>();
        const std::string detail = t[5].cast<std::string>();
        const Ref owner = read_ref(t[6]);
        auto target_rows = t[7].cast<py::list>();

        const std::string mapped = edge_kind(kind);

        const long count = static_cast<long>(target_rows.size());
        if (state == "resolved" && count != 1) {
            throw BuildError("resolved " + kind + " must name one target");
        }
        if (state == "candidate" && count < 1) {
            throw BuildError("candidate " + kind + " must name a plausible target");
        }
        if (state == "unresolved" && count != 0) {
            throw BuildError("unresolved " + kind + " must not name a target");
        }

        auto lookup = [&](const Ref& ref) -> const Node& {
            const auto found =
                index.find(IndexKey(ref.path, ref.qualified_name, ref.start_line, ref.start_col));
            if (found == index.end()) {
                throw BuildError("resolution refers to unknown symbol " + ref.qualified_name +
                                 " at " + ref.path + ":" + std::to_string(ref.start_line));
            }
            return nodes[found->second];
        };

        const Node& owner_node = lookup(owner);
        std::vector<std::string> target_ids;
        std::unordered_set<std::string> seen;
        for (const auto& target_row : target_rows) {
            const Node& target = lookup(read_ref(target_row));
            if (!seen.insert(target.id).second) {
                throw BuildError(kind + " resolution repeats a target");
            }
            target_ids.push_back(target.id);
        }

        py::object target_id = py::none();
        if (state == "resolved") target_id = py::str(target_ids[0]);
        py::list candidate_ids;
        if (state == "candidate") {
            for (const auto& id : target_ids) candidate_ids.append(id);
        }
        edges.append(py::make_tuple(mapped, owner_node.id, target_id, py::tuple(candidate_ids),
                                    ev_path, ev_line, method, state, detail));
    }

    py::list node_list;
    for (const Node& n : nodes) node_list.append(node_tuple(n));
    return py::make_tuple(node_list, edges);
}

}  // namespace

PYBIND11_MODULE(_builder, m) {
    m.doc() = "Native graph builder (primitive in, primitive out).";
    py::register_exception_translator([](std::exception_ptr p) {
        try {
            if (p) std::rethrow_exception(p);
        } catch (const BuildError& e) {
            py::object models = py::module_::import("pycartograph.graph.models");
            PyErr_SetString(models.attr("GraphError").ptr(), e.what());
        }
    });
    m.def("build", &build, py::arg("definitions"), py::arg("resolutions"));
}
