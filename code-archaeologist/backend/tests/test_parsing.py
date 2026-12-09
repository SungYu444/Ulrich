"""Tree-sitter extraction and import resolution (pure unit tests)."""

from __future__ import annotations

import pytest

from app.parsing.extract import parse_source, stable_symbol_key
from app.parsing.processor import ImportResolver


def _by_name(result):
    return {s.qualified_name: s for s in result.symbols}


def test_python_symbols_imports_and_docstrings():
    src = '''"""Module doc."""
import os, json as j
from .base import Base, helper as h
from ..pkg import *

LIMIT = 10


@decorator
def top(a, b=1) -> int:  # trailing comment
    """Adds things."""
    def inner():
        pass
    return a


class Service(Base):
    """A service."""

    async def run(self):
        return 1

    @property
    def name(self):
        return "x"

    @name.setter
    def name(self, v):
        pass


if TYPE_CHECKING:
    from typing import Any
'''
    r = parse_source("python", src)
    syms = _by_name(r)
    assert syms["LIMIT"].kind == "variable"
    top = syms["top"]
    assert top.kind == "function"
    assert top.start_line == 9  # includes the decorator
    assert top.end_line == 14
    assert top.signature == "def top(a, b=1) -> int"
    assert top.docstring == "Adds things."
    assert syms["top.inner"].parent == "top"
    assert syms["Service"].kind == "class" and syms["Service"].docstring == "A service."
    assert syms["Service.run"].kind == "method"
    assert syms["Service.run"].signature.startswith("async def run")
    # Redefinition (property setter) keeps a distinct identity.
    assert "Service.name" in syms and "Service.name#2" in syms
    mods = {(i.module, tuple(i.names)) for i in r.imports}
    assert ("os", ()) in mods and ("json", ()) in mods
    assert (".base", ("Base", "helper")) in mods
    assert ("..pkg", ("*",)) in mods
    assert ("typing", ("Any",)) in mods
    assert not r.has_errors


def test_typescript_symbols():
    src = '''import React, { useState as useS } from "react";
import * as path from "./path";
export { thing } from "./thing";

/** Shape of a user. */
export interface User { id: string }
export type Id = string;
export enum Color { Red }

// Adds numbers.
export function add(a: number, b: number): number {
  return a + b;
}

export const handler = async (req: Request): Promise<void> => {};
const CONFIG = { a: 1 };

export default class Store<T> extends Base {
  private items: T[] = [];
  get(id: string): T | undefined { return undefined; }
  static create() { return new Store(); }
}
'''
    r = parse_source("typescript", src)
    syms = _by_name(r)
    assert syms["User"].kind == "interface" and syms["User"].docstring == "Shape of a user."
    assert syms["Id"].kind == "type"
    assert syms["Color"].kind == "enum"
    assert syms["add"].kind == "function" and syms["add"].docstring == "Adds numbers."
    assert syms["add"].signature == "function add(a: number, b: number): number"
    assert syms["handler"].kind == "function"
    assert syms["CONFIG"].kind == "variable"
    assert syms["Store"].kind == "class"
    assert syms["Store.get"].kind == "method" and syms["Store.create"].kind == "method"
    mods = {(i.module, tuple(i.names), i.kind) for i in r.imports}
    assert ("react", ("React", "useS"), "import") in mods or ("react", ("React", "useState"), "import") in mods
    assert ("./path", ("*",), "import") in mods
    assert ("./thing", ("thing",), "reexport") in mods


def test_tsx_and_javascript():
    tsx = "export function App(): JSX.Element { return <div>hi</div>; }\n"
    assert _by_name(parse_source("tsx", tsx))["App"].kind == "function"
    js = '''const fs = require("fs");
const helper = function () {};
module.exports = { helper };
class A { m() {} }
'''
    r = parse_source("javascript", js)
    syms = _by_name(r)
    assert syms["helper"].kind == "function"
    assert syms["A.m"].kind == "method"
    assert [(i.module, i.kind) for i in r.imports] == [("fs", "require")]


def test_go_symbols():
    src = '''package main

import (
	"fmt"
	alias "example.com/mod/pkg/util"
)

// Version of the app.
const Version = "1"

// Store keeps things.
type Store struct{ n int }

type Reader interface{ Read() }

// Get returns n.
func (s *Store) Get() int { return s.n }

func main() { fmt.Println(Version) }
'''
    r = parse_source("go", src)
    syms = _by_name(r)
    assert syms["Version"].kind == "variable" and syms["Version"].docstring == "Version of the app."
    assert syms["Store"].kind == "struct" and syms["Store"].docstring == "Store keeps things."
    assert syms["Reader"].kind == "interface"
    assert syms["Store.Get"].kind == "method" and syms["Store.Get"].docstring == "Get returns n."
    assert syms["main"].kind == "function"
    assert {(i.module, tuple(i.names)) for i in r.imports} == {("fmt", ()), ("example.com/mod/pkg/util", ("alias",))}


def test_syntax_errors_are_tolerated():
    r = parse_source("python", "def ok():\n    return 1\n\ndef broken(:\n")
    assert r.has_errors
    assert "ok" in _by_name(r)


def test_unsupported_language():
    with pytest.raises(ValueError):
        parse_source("cobol", "")


def test_stable_key_survives_rename_and_edit():
    a = stable_symbol_key("src/permissions.py", "function", "check_permission")
    assert a == stable_symbol_key("src/permissions.py", "function", "check_permission")
    assert a != stable_symbol_key("src/permissions.py", "method", "check_permission")
    assert a != stable_symbol_key("src/other.py", "function", "check_permission")
    # body edits don't change the key, but do change the body hash
    v1 = parse_source("python", "def f():\n    return 1\n").symbols[0]
    v2 = parse_source("python", "def f():\n    return 2\n").symbols[0]
    v3 = parse_source("python", "def f():\n        return 1\n").symbols[0]
    assert v1.body_hash != v2.body_hash
    assert v1.body_hash == v3.body_hash  # whitespace-insensitive


def test_import_resolver():
    files = {"src/app.py", "src/authz.py", "src/pkg/__init__.py", "src/pkg/mod.py", "web/client.ts",
             "web/util.js", "web/components/index.tsx", "lib/out.ts", "pkg/util/u.go", "main.go"}
    r = ImportResolver(files, go_module="example.com/mod")
    assert r.resolve("python", "src/app.py", "src.authz") == "src/authz.py"
    assert r.resolve("python", "src/app.py", "authz") == "src/authz.py"  # src/ layout
    assert r.resolve("python", "src/pkg/mod.py", ".") == "src/pkg/__init__.py"
    assert r.resolve("python", "src/pkg/mod.py", "..authz") == "src/authz.py"
    assert r.resolve("python", "src/app.py", "os") is None
    assert r.resolve("javascript", "web/util.js", "./client") == "web/client.ts"
    assert r.resolve("typescript", "web/client.ts", "./components") == "web/components/index.tsx"
    assert r.resolve("typescript", "web/client.ts", "../lib/out.js") == "lib/out.ts"
    assert r.resolve("typescript", "web/client.ts", "../../escape") is None
    assert r.resolve("typescript", "web/client.ts", "react") is None
    assert r.resolve("go", "main.go", "example.com/mod/pkg/util") == "pkg/util"
    assert r.resolve("go", "main.go", "fmt") is None
