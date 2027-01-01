"""Tree-sitter extraction and import resolution (pure unit tests)."""

from __future__ import annotations

import pytest

from app.ingestion.languages import CODE_LANGUAGES, detect_language
from app.parsing.extract import SUPPORTED_LANGUAGES, parse_source, stable_symbol_key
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


def test_java_symbols():
    src = '''package com.example.notes;
import java.util.List;
import static java.util.Collections.emptyList;
import com.example.notes.auth.*;

/** Permission checks. */
public class Authz {
    public static final int LIMIT = 10;
    public Authz() {}

    /** Return True when allowed. */
    public boolean checkPermission(User user, String permission) {
        return true;
    }

    public enum Role { ADMIN }
    public interface Checker { boolean check(); }
    public static class Nested { void m() {} }
}
'''
    r = parse_source("java", src)
    syms = _by_name(r)
    assert syms["Authz"].kind == "class" and syms["Authz"].docstring == "Permission checks."
    assert syms["Authz.LIMIT"].kind == "variable"
    assert syms["Authz.Authz"].kind == "method"
    assert syms["Authz.checkPermission"].kind == "method"
    assert syms["Authz.checkPermission"].docstring == "Return True when allowed."
    assert "checkPermission(User user, String permission)" in syms["Authz.checkPermission"].signature
    assert syms["Authz.Role"].kind == "enum"
    assert syms["Authz.Checker"].kind == "interface"
    assert syms["Authz.Checker.check"].kind == "method"
    assert syms["Authz.Nested.m"].kind == "method"
    mods = {(i.module, tuple(i.names), i.kind) for i in r.imports}
    assert ("java.util.List", ("List",), "import") in mods
    assert ("java.util.Collections.emptyList", ("emptyList",), "static") in mods
    assert ("com.example.notes.auth", ("*",), "import") in mods
    assert not r.has_errors


def test_rust_symbols():
    src = '''use std::collections::HashMap;
use crate::authz::{check_permission, Role};
use super::util;
use crate::foo::bar as baz;
mod nested;

/// Cache TTL in seconds.
pub const CACHE_TTL_SECONDS: u64 = 37;

/// Permission checks.
pub struct Authz { n: i32 }

pub enum Role { Admin }
pub trait Checker { fn check(&self) -> bool; }

impl Authz {
    /// Get returns n.
    pub fn get(&self) -> i32 { self.n }
}

impl Checker for Authz {
    fn check(&self) -> bool { true }
}

pub fn top(a: i32) -> i32 { a }
pub type Id = String;
mod inner { pub fn helper() {} }
'''
    r = parse_source("rust", src)
    syms = _by_name(r)
    assert syms["CACHE_TTL_SECONDS"].kind == "variable"
    assert syms["CACHE_TTL_SECONDS"].docstring == "Cache TTL in seconds."
    assert syms["Authz"].kind == "struct" and syms["Authz"].docstring == "Permission checks."
    assert syms["Role"].kind == "enum"
    assert syms["Checker"].kind == "interface"
    assert syms["Checker.check"].kind == "method"
    assert syms["Authz.get"].kind == "method" and syms["Authz.get"].docstring == "Get returns n."
    assert syms["Authz.check"].kind == "method"
    assert syms["top"].kind == "function"
    assert syms["Id"].kind == "type"
    assert syms["inner.helper"].kind == "function"
    mods = {(i.module, tuple(i.names), i.kind) for i in r.imports}
    assert ("std::collections::HashMap", ("HashMap",), "import") in mods
    assert ("crate::authz::check_permission", ("check_permission",), "import") in mods
    assert ("crate::authz::Role", ("Role",), "import") in mods
    assert ("super::util", ("util",), "import") in mods
    assert ("crate::foo::bar", ("baz",), "import") in mods
    assert ("nested", (), "mod") in mods
    assert not r.has_errors


def test_csharp_symbols():
    src = '''using System;
using System.Collections.Generic;
using Auth = Example.Notes.Authz;
using static System.Math;

namespace Example.Notes;

/// <summary>Permission checks.</summary>
public class Authz
{
    public const int Limit = 10;
    public Authz() {}
    public int Count { get; set; }

    /// <summary>Return True when allowed.</summary>
    public bool CheckPermission(User user, string permission)
    {
        return true;
    }

    public enum Role { Admin }
    public interface IChecker { bool Check(); }
    public record Point(int X, int Y);
    public struct Pair { public int A; }
    public class Nested { public void M() {} }
}
'''
    r = parse_source("csharp", src)
    syms = _by_name(r)
    assert syms["Authz"].kind == "class" and syms["Authz"].docstring == "Permission checks."
    assert syms["Authz.Limit"].kind == "variable"
    assert syms["Authz.Authz"].kind == "method"
    assert syms["Authz.Count"].kind == "variable"
    assert syms["Authz.CheckPermission"].kind == "method"
    assert syms["Authz.CheckPermission"].docstring == "Return True when allowed."
    assert syms["Authz.Role"].kind == "enum"
    assert syms["Authz.IChecker"].kind == "interface"
    assert syms["Authz.IChecker.Check"].kind == "method"
    assert syms["Authz.Point"].kind == "class"
    assert syms["Authz.Pair"].kind == "struct"
    assert syms["Authz.Nested.M"].kind == "method"
    mods = {(i.module, tuple(i.names), i.kind) for i in r.imports}
    assert ("System", ("System",), "import") in mods
    assert ("System.Collections.Generic", ("Generic",), "import") in mods
    assert ("Example.Notes.Authz", ("Auth",), "import") in mods
    assert ("System.Math", ("Math",), "static") in mods
    assert not r.has_errors


def test_kotlin_symbols():
    src = '''package com.example.notes
import com.example.notes.auth.Checker

/** Permission checks. */
class Authz {
    val limit = 10
    fun checkPermission(user: String): Boolean {
        return true
    }
    companion object {
        fun create(): Authz = Authz()
    }
}

interface Checker {
    fun check(): Boolean
}

enum class Role { ADMIN }
fun topLevel(): Int = 1
'''
    r = parse_source("kotlin", src)
    syms = _by_name(r)
    assert syms["Authz"].kind == "class" and syms["Authz"].docstring == "Permission checks."
    assert syms["Authz.limit"].kind == "variable"
    assert syms["Authz.checkPermission"].kind == "method"
    assert syms["Authz.create"].kind == "method"
    assert syms["Checker"].kind == "interface"
    assert syms["Checker.check"].kind == "method"
    assert syms["Role"].kind == "enum"
    assert syms["topLevel"].kind == "function"
    assert ("com.example.notes.auth.Checker", ("Checker",), "import") in {
        (i.module, tuple(i.names), i.kind) for i in r.imports}
    assert not r.has_errors

    recovered = parse_source("kotlin", "class Outer { class Inner { fun m() {} } }\n")
    names = {s.qualified_name for s in recovered.symbols}
    assert {"Outer", "Outer.Inner", "Outer.Inner.m"} <= names
    wildcard = parse_source("kotlin", "import com.example.*\n")
    assert ("com.example.*", ("*",), "import") in {
        (i.module, tuple(i.names), i.kind) for i in wildcard.imports}


def test_ruby_symbols():
    src = '''require "json"
require_relative "authz"

# Permission checks.
class Authz
  LIMIT = 10
  def check_permission(user)
    true
  end
  def self.build
    new
  end
end

def helper
end
'''
    r = parse_source("ruby", src)
    syms = _by_name(r)
    assert syms["Authz"].kind == "class" and syms["Authz"].docstring == "Permission checks."
    assert syms["Authz.LIMIT"].kind == "variable"
    assert syms["Authz.check_permission"].kind == "method"
    assert syms["Authz.build"].kind == "method"
    assert syms["helper"].kind == "function"
    mods = {(i.module, i.kind) for i in r.imports}
    assert ("json", "import") in mods
    assert ("authz", "relative") in mods
    assert not r.has_errors


def test_c_and_cpp_symbols():
    c = parse_source("c", '''#include "authz.h"
#include <stdio.h>

/* Permission checks. */
int check_permission(const char *user) {
    return 1;
}

struct Authz { int n; };
enum Role { ADMIN };
typedef int Count;
''')
    syms = _by_name(c)
    assert syms["check_permission"].kind == "function"
    assert syms["check_permission"].docstring == "Permission checks."
    assert syms["Authz"].kind == "struct"
    assert syms["Authz.n"].kind == "variable"
    assert syms["Role"].kind == "enum"
    assert syms["Count"].kind == "type"
    assert ("authz.h", "include") in {(i.module, i.kind) for i in c.imports}
    assert ("stdio.h", "system") in {(i.module, i.kind) for i in c.imports}
    pointers = parse_source("c", "int (*fp)(int);\nint fp2(int);\nchar *name(void);\n")
    assert {s.name for s in pointers.symbols} == {"fp2", "name"}
    methods = parse_source("cpp", "class A {\n public:\n  A();\n  ~A();\n  A& operator=(const A&);\n};\n")
    assert {s.qualified_name for s in methods.symbols} >= {"A", "A.A", "A.~A", "A.operator="}

    cpp = parse_source("cpp", '''#include "authz.hpp"

namespace notes {
class Authz {
public:
    // Permission checks.
    bool checkPermission();
};
bool Authz::checkPermission() { return true; }
}
int top() { return 1; }
''')
    syms = _by_name(cpp)
    assert syms["notes.Authz"].kind == "class"
    assert syms["notes.Authz.checkPermission"].kind == "method"
    assert syms["notes.Authz.checkPermission#2"].kind == "method"
    assert syms["top"].kind == "function"
    assert not cpp.has_errors


def test_new_language_syntax_errors_are_tolerated():
    r = parse_source("java", "class Ok { void m() {} }\nclass Broken {\n")
    assert r.has_errors
    assert "Ok" in _by_name(r)
    r = parse_source("rust", "fn ok() {}\nfn broken( {\n")
    assert r.has_errors
    assert "ok" in _by_name(r)
    r = parse_source("csharp", "class Ok { void M() {} }\nclass Broken {\n")
    assert r.has_errors
    assert "Ok" in _by_name(r)
    r = parse_source("kotlin", "fun ok(): Int = 1\nfun broken(\n")
    assert r.has_errors
    assert "ok" in _by_name(r)
    r = parse_source("ruby", "def ok; 1; end\ndef broken(\n")
    assert r.has_errors
    assert "ok" in _by_name(r)
    r = parse_source("c", "int ok(void) { return 1; }\nint broken( {\n")
    assert r.has_errors
    assert "ok" in _by_name(r)
    r = parse_source("cpp", "int ok() { return 1; }\nint broken( {\n")
    assert r.has_errors
    assert "ok" in _by_name(r)


def test_detect_language_and_supported_set():
    assert detect_language("src/Authz.java") == "java"
    assert detect_language("src/lib.rs") == "rust"
    assert detect_language("Program.cs") == "csharp"
    assert detect_language("src/Authz.kt") == "kotlin"
    assert detect_language("lib/authz.rb") == "ruby"
    assert detect_language("src/authz.c") == "c"
    assert detect_language("src/authz.cpp") == "cpp"
    assert detect_language("src/authz.py") == "python"
    assert CODE_LANGUAGES == set(SUPPORTED_LANGUAGES)
    assert {"java", "rust", "csharp", "kotlin", "ruby", "c", "cpp"} <= SUPPORTED_LANGUAGES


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


def test_import_resolver_java_rust_csharp():
    files = {
        "src/main/java/com/example/notes/Authz.java",
        "src/main/java/com/example/notes/auth/Checker.java",
        "src/lib.rs", "src/authz.rs", "src/util.rs", "src/foo.rs", "src/nested.rs",
        "src/authz/inner.rs",
        "Example/Notes/Authz.cs", "Program.cs",
    }
    r = ImportResolver(files)
    importer = "src/main/java/com/example/notes/Authz.java"
    assert r.resolve("java", importer, "com.example.notes.Authz") == importer
    assert r.resolve("java", importer, "com.example.notes.auth") == "src/main/java/com/example/notes/auth"
    assert r.resolve("java", importer, "java.util.List") is None
    assert r.resolve("rust", "src/lib.rs", "crate::authz") == "src/authz.rs"
    assert r.resolve("rust", "src/lib.rs", "crate::authz::check_permission") == "src/authz.rs"
    assert r.resolve("rust", "src/authz.rs", "super::util") == "src/util.rs"
    assert r.resolve("rust", "src/lib.rs", "nested") == "src/nested.rs"
    assert r.resolve("rust", "src/authz.rs", "inner") == "src/authz/inner.rs"
    assert r.resolve("rust", "src/lib.rs", "std::collections::HashMap") is None
    assert r.resolve("csharp", "Program.cs", "Example.Notes.Authz") == "Example/Notes/Authz.cs"
    assert r.resolve("csharp", "Program.cs", "Example.Notes") == "Example/Notes"
    assert r.resolve("csharp", "Program.cs", "System") is None


def test_import_resolver_kotlin_ruby_c_cpp():
    files = {
        "src/main/kotlin/com/example/notes/Authz.kt",
        "src/main/kotlin/com/example/notes/auth/Checker.kt",
        "lib/notes/authz.rb",
        "app/client.rb",
        "include/authz.h",
        "include/stdio.h",
        "src/authz.c",
        "src/authz.hpp",
    }
    r = ImportResolver(files)
    assert r.resolve("kotlin", "src/main/kotlin/com/example/notes/Authz.kt",
                     "com.example.notes.auth.Checker") == "src/main/kotlin/com/example/notes/auth/Checker.kt"
    assert r.resolve("kotlin", "src/main/kotlin/com/example/notes/Authz.kt", "kotlin.collections.List") is None
    assert r.resolve("ruby", "app/client.rb", "notes/authz") == "lib/notes/authz.rb"
    assert r.resolve("ruby", "app/client.rb", "json") is None
    assert r.resolve("c", "src/authz.c", "authz.h", "include") == "include/authz.h"
    assert r.resolve("c", "src/authz.c", "stdio.h", "system") is None
    assert r.resolve("cpp", "src/main.cpp", "authz.hpp", "include") == "src/authz.hpp"
