from pathlib import Path

import pytest
from jedi.inference.compiled.subprocess import functions

from changeripple.core.model import RawIndex
from changeripple.indexers import python_types
from changeripple.indexers.python import index_python


def index(root: Path, files: dict[str, str]) -> RawIndex:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return index_python(root, files)


def edges(document: RawIndex) -> list[str]:
    return [
        f"{e.source} {e.kind} {e.target}" + (f" via {', '.join(e.via)}" if e.via else "")
        for e in document.edges
    ]


DISCOUNT = "def calculate_discount(p): return p\ndef unrelated(): return 1\n"
USE = "shop/use.py#total:function"
TARGET = "shop/pricing/discount.py#calculate_discount:function"
PACKAGE = {
    "shop/__init__.py": "",
    "shop/pricing/__init__.py": "",
    "shop/pricing/discount.py": DISCOUNT,
}


@pytest.mark.parametrize(
    "code",
    [
        "from shop.pricing.discount import calculate_discount\n"
        "def total(): return calculate_discount(1)",
        "from shop.pricing.discount import calculate_discount as gd\ndef total(): return gd(1)",
        "from .pricing.discount import calculate_discount\n"
        "def total(): return calculate_discount(1)",
        "from .pricing import discount\ndef total(): return discount.calculate_discount(1)",
        "from . import pricing\ndef total(): return pricing.discount.calculate_discount(1)",
        "import shop.pricing.discount\n"
        "def total(): return shop.pricing.discount.calculate_discount(1)",
        "import shop.pricing.discount as d\ndef total(): return d.calculate_discount(1)",
        "from shop.pricing.discount import *\ndef total(): return calculate_discount(1)",
        "def total():\n    from shop.pricing.discount import calculate_discount\n"
        "    return calculate_discount(1)",
    ],
)
def test_every_import_form_gives_exactly_one_edge(tmp_path: Path, code: str) -> None:
    document = index(tmp_path, {**PACKAGE, "shop/use.py": code})

    assert edges(document) == [f"{USE} calls {TARGET}"]
    assert document.unresolved == ()


def test_reexports_resolve_to_the_original_definition(tmp_path: Path) -> None:
    document = index(
        tmp_path,
        {
            **PACKAGE,
            "shop/pricing/__init__.py": "from .discount import calculate_discount as get_discount",
            "shop/__init__.py": "from .pricing import *",
            "shop/use.py": "from shop import get_discount as gd\ndef total(): return gd(1)",
        },
    )

    assert f"{USE} calls {TARGET} via shop/__init__.py, shop/pricing/__init__.py" in edges(document)
    assert not [e for e in edges(document) if "unrelated" in e]


def test_unused_and_broken_imports(tmp_path: Path) -> None:
    document = index(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/setup.py": "x = 1",
            "app/main.py": "import app.setup\nfrom .gone import y\nfrom app.nope import z\n"
            "import requests\nimport os",
        },
    )

    assert edges(document) == ["app/main.py#:module imports app/setup.py#:module"]
    assert [(u.line, u.reason) for u in document.unresolved] == [
        (2, "module not found"),
        (3, "module not found"),
    ]


def test_local_names_hide_imported_ones(tmp_path: Path) -> None:
    document = index(
        tmp_path,
        {
            "lib.py": "def save(): pass",
            "use.py": "from lib import save\ndef a(save): save()\n"
            "def b():\n    save = print\n    save()\ndef c(): return [save for save in []]",
        },
    )

    assert not [e for e in edges(document) if "#save" in e]


def test_classes_methods_and_typed_values(tmp_path: Path) -> None:
    document = index(
        tmp_path,
        {
            "store.py": (
                "class Store:\n    def save(self): self.flush()\n    def flush(self): ...\n"
                "class Disk(Store):\n    def __init__(self): ...\n"
                "    def save(self): super().save()\n"
            ),
            "use.py": (
                "from store import Disk, Store\n"
                "def typed(store: Store): store.save()\n"
                "def created():\n    disk = Disk()\n    disk.save()\n"
                "def unknown(x): x.save(); x.strip()\n"
            ),
        },
    )

    assert edges(document) == [
        "store.py#Disk.save:method calls store.py#Store.save:method",
        "store.py#Disk:class extends store.py#Store:class",
        "store.py#Store.save:method calls store.py#Store.flush:method",
        "use.py#created:function calls store.py#Disk.__init__:method",
        "use.py#created:function calls store.py#Disk.save:method",
        "use.py#created:function calls store.py#Disk:class",
        "use.py#typed:function may_call store.py#Disk.save:method",
        "use.py#typed:function calls store.py#Store.save:method",
        "use.py#typed:function references store.py#Store:class",
    ]
    assert [(u.line, u.text) for u in document.unresolved] == [(6, "x.save")]


def test_decorators_and_callbacks(tmp_path: Path) -> None:
    document = index(
        tmp_path,
        {
            "a.py": "def log(f): return f\ndef retry(n): return log\ndef on_done(): ...\n"
            "@log\n@retry(3)\ndef job(): run(callback=on_done)\n",
        },
    )

    assert edges(document) == [
        "a.py#job:function calls a.py#log:function",
        "a.py#job:function references a.py#on_done:function",
        "a.py#job:function calls a.py#retry:function",
        "a.py#retry:function references a.py#log:function",
    ]


def test_dynamic_code_is_reported(tmp_path: Path) -> None:
    document = index(
        tmp_path,
        {"a.py": "def f(n):\n    HANDLERS[n]()\n    getattr(f, n)()\n    import_module(n)\n"},
    )

    assert [(u.line, u.reason) for u in document.unresolved] == [
        (2, "dynamic"),
        (3, "dynamic attribute"),
        (4, "dynamic import"),
    ]


FASTAPI = {
    "app/__init__.py": "",
    "app/config.py": "class Settings:\n    API: str = '/api/v1'\nsettings = Settings()\n",
    "app/deps.py": (
        "from typing import Annotated\nfrom fastapi import Depends\n"
        "def get_db(): ...\nSessionDep = Annotated[object, Depends(get_db)]\ndef admin(): ...\n"
    ),
    "app/models.py": (
        "from sqlmodel import SQLModel\nclass Item(SQLModel, table=True): ...\n"
        "class Log(Base):\n    __tablename__ = 'audit_log'\n"
    ),
    "app/items.py": (
        "from fastapi import APIRouter, Depends\nfrom sqlmodel import select\n"
        "from app.deps import SessionDep, admin\nfrom app.models import Item, Log\n"
        "router = APIRouter(prefix='/items')\n"
        "@router.get('/{id}', dependencies=[Depends(admin)])\n"
        "def read(session: SessionDep): return session.get(Item, 1)\n"
        "@router.post('/')\n"
        "def create(session: SessionDep, data):\n"
        "    item = Item.model_validate(data)\n    session.add(item)\n    session.add(Log())\n"
        "def total(session): return session.exec(select(Item.id))\n"
    ),
    "app/main.py": (
        "from fastapi import APIRouter, FastAPI\nfrom app import items\n"
        "from app.config import settings\napi = APIRouter()\napi.include_router(items.router)\n"
        "app = FastAPI()\napp.include_router(api, prefix=settings.API)\n"
    ),
}


def test_fastapi_routes_dependencies_and_tables(tmp_path: Path) -> None:
    found = edges(index(tmp_path, FASTAPI))

    read = "app/items.py#GET /api/v1/items/{id}:route"
    assert f"{read} handles app/items.py#read:function" in found
    assert f"{read} calls app/deps.py#admin:function" in found
    assert "app/items.py#read:function calls app/deps.py#SessionDep:variable" in found
    assert "app/deps.py#SessionDep:variable calls app/deps.py#get_db:function" in found
    assert "app/items.py#read:function reads_table app/models.py#item:db_table" in found
    assert "app/items.py#create:function writes_table app/models.py#item:db_table" in found
    assert "app/items.py#total:function reads_table app/models.py#item:db_table" in found


def test_pytest_tests_fixtures_and_requests(tmp_path: Path) -> None:
    document = index(
        tmp_path,
        {
            **FASTAPI,
            "tests/conftest.py": (
                "import pytest\n@pytest.fixture\ndef client(): ...\n"
                "@pytest.fixture(autouse=True)\ndef clean(): ...\n"
            ),
            "tests/api/test_items.py": (
                "import pytest\nfrom app.config import settings\n"
                "@pytest.fixture\ndef token(client): ...\n"
                "def test_read(client, token):\n"
                "    client.get(f'{settings.API}/items/{token}?x=1')\n"
                "class TestMore:\n    def setup_method(self): ...\n    def test_two(self): ...\n"
                "    def helper(self): ...\n"
            ),
        },
    )
    test = "tests/api/test_items.py#test_read:test"

    assert [n.id for n in document.nodes if n.kind == "test"] == [
        "tests/api/test_items.py#TestMore.test_two:test",
        test,
    ]
    assert [e for e in edges(document) if e.startswith("tests/") and "calls" in e] == [
        "tests/api/test_items.py#TestMore.test_two:test calls "
        "tests/api/test_items.py#TestMore.setup_method:method",
        "tests/api/test_items.py#TestMore.test_two:test calls tests/conftest.py#clean:function",
        f"{test} calls tests/api/test_items.py#token:function",
        f"{test} calls tests/conftest.py#clean:function",
        f"{test} calls tests/conftest.py#client:function",
        "tests/api/test_items.py#token:function calls tests/conftest.py#client:function",
    ]
    assert [(x.source, x.method, x.path) for x in document.links] == [
        (test, "GET", "/api/v1/items/{}")
    ]


def hashes(root: Path, code: str) -> dict[str, tuple[str, str]]:
    document = index(root, {"a.py": code})
    return {n.id: (n.signature_hash, n.body_hash) for n in document.nodes}


def test_only_real_edits_change_hashes(tmp_path: Path) -> None:
    f = "a.py#f:function"
    before = hashes(tmp_path, "def f(a):\n    if a:\n        g(a, 'x')\n    h()\n")
    same = hashes(
        tmp_path,
        "# note\ndef f(\n    a,\n):\n    '''Docs.'''\n    if a:  # why\n"
        '        g(\n            a,\n            "x",\n        )\n\n    h()\n',
    )
    moved = hashes(tmp_path, "def f(a):\n    if a:\n        g(a, 'x')\n        h()\n")
    signature = hashes(tmp_path, "def f(a, b=1):\n    if a:\n        g(a, 'x')\n    h()\n")

    assert same[f] == before[f]
    assert moved[f][1] != before[f][1]
    assert signature[f][0] != before[f][0]
    assert signature[f][1] == before[f][1]


def test_module_code_and_methods_change_only_their_own_node(tmp_path: Path) -> None:
    before = hashes(tmp_path, "run(1)\nX = 1\nclass A:\n    y = 1\n    def m(self): return 1\n")
    after = hashes(tmp_path, "run(2)\nX = 1\nclass A:\n    y = 1\n    def m(self): return 2\n")

    changed = {name for name in before if before[name] != after[name]}
    assert changed == {"a.py#:module", "a.py#A.m:method"}


def test_broken_code_is_still_indexed(tmp_path: Path) -> None:
    document = index(tmp_path, {"a.py": "def ok(): ...\ndef broken(:\n  x = (\n"})

    assert "a.py#ok:function" in {n.id for n in document.nodes}


def test_repository_code_is_never_run(tmp_path: Path) -> None:
    marker = tmp_path / "ran.txt"
    evil = (
        f"open({str(marker)!r}, 'w')\nclass A:\n    def save(self): ...\ndef make(): return A()\n"
    )
    index(
        tmp_path,
        {
            "evil.py": evil,
            "setup.py": evil,
            "conftest.py": evil,
            "use.py": "from evil import make\ndef f():\n    a = make()\n    a.save()\n",
        },
    )

    assert not marker.exists()


def test_jedi_can_import_only_the_standard_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "ran.txt"
    (tmp_path / "evil.py").write_text(f"open({str(marker)!r}, 'w')")
    imported: list[str] = []
    monkeypatch.setattr(
        python_types, "_import_compiled", lambda _, name, path: imported.append(name)
    )

    # The function Jedi itself calls to import a module
    for name in ("evil", "pytest", "antigravity", "math", "os.path"):
        functions.load_module(None, dotted_name=name, sys_path=[str(tmp_path)])

    assert imported == ["math", "os.path"]
    assert not marker.exists()


def test_special_methods_are_used_wherever_the_class_is(tmp_path: Path) -> None:
    document = index(
        tmp_path,
        {
            "box.py": "class Box:\n    def __init__(self): ...\n"
            "    def __getitem__(self, key): return find(key)\ndef find(key): ...\n",
            "use.py": "from box import Box\ndef run(): return Box()[1]\n",
        },
    )

    assert "box.py#Box:class may_call box.py#Box.__getitem__:method" in edges(document)
    assert "use.py#run:function calls box.py#Box:class" in edges(document)


def test_using_a_property_links_its_getter_and_setter(tmp_path: Path) -> None:
    document = index(
        tmp_path,
        {
            "a.py": "class A:\n    @property\n    def x(self): ...\n"
            "    @x.setter\n    def x(self, v): ...\n"
            "def run():\n    a = A()\n    a.x = 1\n",
        },
    )

    assert "a.py#run:function references a.py#A.x:method" in edges(document)
    assert "a.py#run:function references a.py#A.x~2:method" in edges(document)


def test_an_import_wins_over_its_fallback(tmp_path: Path) -> None:
    document = index(
        tmp_path,
        {
            "real.py": "def main(): ...\n",
            "lib.py": "try:\n    from real import main\nexcept ImportError:\n    def main(): ...\n",
            "use.py": "import lib\ndef run(): lib.main()\n",
        },
    )

    assert "use.py#run:function calls real.py#main:function via lib.py" in edges(document)


def test_the_type_of_an_attribute_is_followed(tmp_path: Path) -> None:
    document = index(
        tmp_path,
        {
            "a.py": "class Stream:\n    def close(self): ...\n"
            "class File(Stream):\n    def close(self): ...\n"
            "class Reader:\n    def __init__(self, stream: Stream):\n        self.stream = stream\n"
            "    def stop(self): self.stream.close()\n",
        },
    )

    assert "a.py#Reader.stop:method calls a.py#Stream.close:method" in edges(document)
    assert "a.py#Reader.stop:method may_call a.py#File.close:method" in edges(document)
