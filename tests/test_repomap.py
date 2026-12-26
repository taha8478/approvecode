import pytest

from approvecode import repomap
from approvecode.repomap import build_repo_map
from approvecode.safety import Rules
from approvecode.tools import execute_tool

PY = """
import os

class Service(Base):
    def __init__(self, name, *args, **kwargs):
        self.name = name

    async def run(self, count=1):
        def inner():  # nested functions are not listed
            pass

def helper(a, b, /, c, *, d):
    return a

async def main():
    pass
"""


def lines_of(text):
    return text.splitlines()


def test_python_symbols(project, make):
    make(project, {"svc.py": PY})
    out = build_repo_map(Rules(project))
    assert out.splitlines()[0] == "# repo map: 1 files, 5 symbols"
    assert "  class Service  (L4)" in out
    assert "    def __init__(self, name, *args, **kwargs)  (L5)" in out
    assert "    def run(self, count)  (L8)" in out
    assert "  def helper(a, b, c, d)  (L12)" in out and "  def main()  (L15)" in out
    assert "inner" not in out


def test_other_languages(project, make):
    make(
        project,
        {
            "app.ts": "export async function load(x) {}\nexport class Store {}\ninterface Props {}\nexport type Id = string\nexport const go = async (a) => {}\nconst notes = 1\n",
            "main.go": "package main\nfunc main() {}\nfunc (s *Server) Start() {}\ntype Server struct {}\ntype Reader interface {}\n",
            "lib.rs": "pub struct Foo;\nimpl Foo {\n    pub fn new() -> Self { Foo }\n}\npub enum Kind {}\nimpl Display for Foo {}\n",
            "a.rb": "module Util\n  class Tool\n    def run; end\n  end\nend\n",
            "Svc.java": "package x;\npublic class Svc {\n}\ninterface Api {}\n",
            "tool.sh": "build() {\n  echo\n}\nfunction deploy() {\n}\n",
            "notes.md": "# hello\n",
        },
    )
    out = build_repo_map(Rules(project))
    for expected in (
        "function load", "class Store", "interface Props", "type Id", "function go",
        "func main", "func (Server) Start", "type Server (struct)", "type Reader (interface)",
        "struct Foo", "fn new", "enum Kind", "impl Foo", "module Util", "class Tool", "def run",
        "class Svc", "interface Api", "function build", "function deploy",
    ):  # fmt: skip
        assert expected in out, expected
    assert "notes.md\n" in out and "notes  " not in out  # listed, but has no symbols


def test_unparsable_and_large_files(project, make, monkeypatch):
    make(project, {"bad.py": "def (:\n", "big.py": "def f():\n    pass\n"})
    monkeypatch.setattr(repomap, "MAX_FILE_BYTES", 5)
    out = build_repo_map(Rules(project))
    assert "bad.py  (could not be parsed)" not in out  # too large is checked first for bad.py too
    assert "(too large to map)" in out
    monkeypatch.setattr(repomap, "MAX_FILE_BYTES", 100_000)
    assert "bad.py  (could not be parsed)" in build_repo_map(Rules(project))


def test_scope_and_errors(project, make):
    make(
        project, {"a/x.py": "def one(): pass\n", "b/y.py": "def two(): pass\n", "t.py": "def three(): pass\n"}
    )
    rules = Rules(project)
    scoped = build_repo_map(rules, "a")
    assert "one" in scoped and "two" not in scoped
    assert "three" in build_repo_map(rules, "t.py") and "one" not in build_repo_map(rules, "t.py")
    with pytest.raises(ValueError, match="does not exist"):
        build_repo_map(rules, "missing")
    with pytest.raises(ValueError, match="excluded"):
        build_repo_map(rules, ".env")


def test_size_limit_and_empty_project(project, make):
    assert "No source files" in build_repo_map(Rules(project))
    make(project, {f"m{i}.py": "def f():\n    pass\n" for i in range(30)})
    out = build_repo_map(Rules(project), max_chars=200)
    assert "more file(s) not shown" in out and len(out) < 500


def test_ignored_files_are_not_mapped(project, make):
    make(
        project,
        {
            "node_modules/x.js": "function evil() {}",
            ".env": "A=1",
            ".gitignore": "gen/\n",
            "gen/g.py": "def g(): pass",
            "ok.py": "def ok(): pass",
        },
    )
    out = build_repo_map(Rules(project))
    assert "ok" in out and "evil" not in out and "def g" not in out


def test_repo_map_tool_and_slash_command(make_agent, project, make, capsys):
    make(project, {"a.py": "def alpha(): pass\n"})
    agent, _ = make_agent([])
    assert "def alpha()" in execute_tool("repo_map", {}, agent.ctx)
    assert "def alpha()" in execute_tool("repo_map", {"path": "a.py"}, agent.ctx)
    agent.handle_slash("/map")
    agent.handle_slash("/map nope")
    out = capsys.readouterr().out
    assert "def alpha()" in out and "does not exist" in out
