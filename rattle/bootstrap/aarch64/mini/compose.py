# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# compose.py TREE MODEL: TREE is a copy of rattle/; MODEL the a64_linux_model repository.
# Puts the arm64 view of the crates at the paths that bootstrap/mounts/sources names, the Bazel
# files' own crate_antt layers and renames evaluated, and adds a line for each other crate.
import os, re, shutil, sys, glob as G

tree, model = map(os.path.abspath, sys.argv[1:3])
FOLDERS = ["lemmas", "proofs", "specs", "src"]
packages = {}

class Any:
    def __getattr__(self, n): return Any()
    def __call__(self, *a, **k): return Any()
    def __iter__(self): return iter(())

class Env(dict):
    def __missing__(self, k):
        b = __builtins__ if isinstance(__builtins__, dict) else __builtins__.__dict__
        return b[k] if k in b else Any()

def package(pkg):
    if pkg in packages: return packages[pkg]
    rules = packages[pkg] = {}
    base = os.path.join(tree, pkg)
    def glob(include, exclude=(), **k):
        def match(ps):
            return {os.path.relpath(f, base) for p in ps for f in G.glob(os.path.join(base, p), recursive=True) if os.path.isfile(f)}
        return sorted(match(include) - match(exclude))
    def rule(kind):
        def make(*a, **k):
            if "name" in k: rules[k["name"]] = (kind, k)
        return make
    env = Env(glob=glob, load=lambda *a, **k: None)
    for kind in ("filegroup", "crate_antt", "rattle_library"): env[kind] = rule(kind)
    for f in ("BUILD.bazel", "BUILD"):
        p = os.path.join(base, f)
        if os.path.exists(p):
            exec(compile(open(p).read(), p, "exec"), env); break
    else: sys.exit("no BUILD in " + pkg)
    return rules

def label(l, here):
    if l.startswith("@"):
        return ("@", l.split(":")[1])
    if l.startswith("//"):
        p, _, n = l[2:].partition(":")
        return (p, n or p.rsplit("/", 1)[-1])
    return (here, l.lstrip(":"))

def from_folder(path):
    parts = path.split("/")
    for i, p in enumerate(parts):
        if p in FOLDERS: return parts[i:]
    return None

# a target's files: [(path from the package, file or text)]
def files(l, here):
    pkg, name = label(l, here)
    if pkg == "@":
        d = os.path.join(model, name)
        return [(os.path.relpath(f, d), f) for f in G.glob(d + "/**/*.antt", recursive=True)]
    rules = package(pkg)
    if name not in rules:
        # rattle_library's macro makes a filegroup NAME_files of the crate's files.
        if name.endswith("_files") and rules.get(name[:-6], ("",))[0] == "rattle_library":
            d = os.path.join(tree, pkg)
            return [(os.path.relpath(f, d), f) for t in ("lemmas", "proofs", "specs") for f in sorted(G.glob(d + "/" + t + "/**/*.antt", recursive=True))]
        f = os.path.join(tree, pkg, name)
        if not os.path.isfile(f): print("NOT FOUND: //%s:%s" % (pkg, name)); return []
        return [(name, f)]
    kind, k = rules[name]
    if kind == "filegroup":
        out = []
        for s in k.get("srcs", []):
            if s.startswith(("//", ":", "@")): out += files(s, pkg)
            else: out.append((s, os.path.join(tree, pkg, s)))
        return out
    if kind == "crate_antt":
        picked = {}
        folders, into, without = k.get("folders", ["specs", "lemmas"]), k.get("into", "specs"), k.get("without", [])
        for layer in k["layers"]:
            for path, f in files(layer, pkg):
                if not path.endswith(".antt"): continue
                parts = from_folder(path)
                folder = into if parts[0] == "src" else parts[0]
                if folder not in folders or parts[1].removesuffix(".antt") in without: continue
                picked["/".join([folder] + parts[1:])] = f
        out = []
        for path, f in picked.items():
            text = f[1] if isinstance(f, tuple) else open(f).read()
            rename = k.get("rename", {})
            for lib, crate in rename.items():
                if not re.search(r"^\s*use \S+ as %s\s*$" % lib, text, re.M):
                    text = re.sub(r"(?m)(^|[^A-Za-z0-9_.])%s\." % lib, r"\1Rattle.%s.specs." % crate, text)
            for lib, crate in rename.items():
                text = re.sub(r"(?m)(^|[^A-Za-z0-9_.])package\.%s\." % lib, r"\1Rattle.%s.specs." % crate, text)
            for m in without:
                text = re.sub(r"(?m)^(pub )?mod %s *\n" % m, "", text)
            out.append((path, ("text", text)))
        return out
    sys.exit("%s:%s is a %s" % (pkg, name, kind))

def compose(pkg, name, dest):
    kind, k = package(pkg)[name]
    got = {}
    base = os.path.join(tree, pkg)
    for d in ("specs", "lemmas", "proofs", "src", "theory"):
        for f in G.glob(os.path.join(base, d, "**", "*"), recursive=True):
            if os.path.isfile(f): got[os.path.relpath(f, base)] = open(f, "rb").read()
    # the root's sources may be another package's
    for s in k.get("srcs", []):
        for path, f in files(s, pkg):
            got.setdefault(path, open(f, "rb").read())
    for l in k.get("specs", []) + k.get("proofs", []):
        for path, f in files(l, pkg):
            got[path] = f[1].encode() if isinstance(f, tuple) else open(f, "rb").read()
    for path, data in got.items():
        p = os.path.join(dest, path); os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write(data)
    return k.get("deps", [])

A = "compiler/backend/aarch64/"
TOP = {  # crate: (the arm64 view's package, the folder that upstream's mounts read)
    "assembler": (A + "virtual", "assembler"),
    "assembler_theory": (A + "proofs/assembler_theory", "assembler_theory"),
    "runtime": (A + "runtime", "runtime"),
    "runtime_theory": (A + "proofs/a64_runtime_theory", "runtime_theory"),
    "link": (A + "proofs/link", "link"),
    "linux": (A + "proofs/a64_linux_claim", "linux"),
    "x64_refinement": (A + "proofs/x64_refinement", "x64_refinement"),
    "x86_processor": (A + "proofs/a64_x86_processor", "x86_processor"),
}
src = os.path.join(tree, "bootstrap/mounts/sources")
lines = [l.split() for f in ("sources", "sources-proofs") for l in open(os.path.join(tree, "bootstrap/mounts", f)) if l.strip() and l[0] != "#"]
folder = {l[0]: l[2] for l in lines if l[1] == "folder"}

seen, todo = {}, []
for crate, (pkg, _) in TOP.items():
    seen[crate] = pkg; todo.append((crate, pkg, crate))
extra, done = [], []
while todo:
    crate, pkg, name = todo.pop()
    package(pkg)
    deps = compose(pkg, name, os.path.join(tree, "view", crate))
    done.append((crate, pkg))
    for d in deps:
        p, n = label(d, pkg)
        kind, _ = package(p).get(n, (None, None))
        if kind != "rattle_library" or n in seen: continue
        if not p.startswith(A):
            if n not in folder: extra.append((n, p))
            seen[n] = p; continue
        seen[n] = p; todo.append((n, p, n))

out = []
for l in open(src):
    w = l.split()
    if len(w) > 2 and w[1] == "folder" and w[0] in seen and seen[w[0]].startswith(A):
        out.append("%s folder view/%s\n" % (w[0], w[0]))
    else: out.append(l)
for c, p in sorted(seen.items()):
    if c not in folder:
        out.append("%s folder %s\n" % (c, "view/" + c if p.startswith(A) else p))
open(src, "w").write("".join(out))
for c, p in sorted(done): print(c, p)
print("other crates:", " ".join(c for c, p in extra))
