"""Deterministic source-code symbol and import extraction with Tree-sitter.

Supported languages: Python, JavaScript, TypeScript, TSX, Go, Java, Rust, C#, Kotlin, Ruby, C, C++.
To add a language,
register a grammar in ``_grammar_loaders`` and an extractor class in ``_EXTRACTORS``.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import cache

from tree_sitter import Language, Node, Parser

MAX_SIGNATURE = 300
MAX_DOCSTRING = 2000


@dataclass
class ExtractedSymbol:
    name: str
    qualified_name: str
    kind: str  # function | method | class | interface | type | enum | struct | variable
    start_line: int  # 1-based, inclusive (includes decorators/export keyword)
    end_line: int
    signature: str
    docstring: str | None
    body_hash: str
    parent: str | None = None


@dataclass
class ExtractedImport:
    module: str
    names: list[str]
    line: int
    kind: str = "import"


@dataclass
class ParseResult:
    symbols: list[ExtractedSymbol] = field(default_factory=list)
    imports: list[ExtractedImport] = field(default_factory=list)
    has_errors: bool = False


def _grammar_loaders() -> dict[str, Callable[[], object]]:
    import tree_sitter_c
    import tree_sitter_c_sharp
    import tree_sitter_cpp
    import tree_sitter_go
    import tree_sitter_java
    import tree_sitter_javascript
    import tree_sitter_kotlin
    import tree_sitter_python
    import tree_sitter_ruby
    import tree_sitter_rust
    import tree_sitter_typescript

    return {
        "python": tree_sitter_python.language,
        "javascript": tree_sitter_javascript.language,
        "typescript": tree_sitter_typescript.language_typescript,
        "tsx": tree_sitter_typescript.language_tsx,
        "go": tree_sitter_go.language,
        "java": tree_sitter_java.language,
        "rust": tree_sitter_rust.language,
        "csharp": tree_sitter_c_sharp.language,
        "kotlin": tree_sitter_kotlin.language,
        "ruby": tree_sitter_ruby.language,
        "c": tree_sitter_c.language,
        "cpp": tree_sitter_cpp.language,
    }


SUPPORTED_LANGUAGES = frozenset({
    "python", "javascript", "typescript", "tsx", "go", "java", "rust", "csharp",
    "kotlin", "ruby", "c", "cpp",
})


@cache
def _language(name: str) -> Language:
    return Language(_grammar_loaders()[name]())


def get_parser(language: str) -> Parser:
    # Parsers are cheap; a new one per call keeps this thread-safe.
    return Parser(_language(language))


def stable_symbol_key(lineage_key: str, kind: str, qualified_name: str) -> str:
    """Identity that survives file renames (lineage) and edits to the symbol body."""
    return hashlib.sha256(f"{lineage_key}\0{kind}\0{qualified_name}".encode()).hexdigest()[:40]


def _text(node: Node | None) -> str:
    return node.text.decode("utf-8", errors="replace") if node is not None and node.text is not None else ""


def _hash(node: Node) -> str:
    return hashlib.sha256(re.sub(rb"\s+", b" ", node.text or b"").strip()).hexdigest()


_COMMENT_TYPES = frozenset({"comment", "line_comment", "block_comment", "documentation_comment"})
_BODY_FIELDS = ("body", "constructor_body")


def _signature(node: Node, body_field: str = "body") -> str:
    body = node.child_by_field_name(body_field)
    if body is None:
        for field in _BODY_FIELDS:
            body = node.child_by_field_name(field)
            if body is not None:
                break
    raw = node.text or b""
    if body is not None:
        end = body.start_byte
        for child in node.children:  # Python: stop at the ':' so comments before the block are excluded
            if child.type == ":" and child.start_byte < body.start_byte:
                end = child.end_byte
        raw = raw[: end - node.start_byte]
    sig = re.sub(r"\s+", " ", raw.decode("utf-8", errors="replace")).strip().rstrip("{:").strip()
    return sig[:MAX_SIGNATURE]


def _strip_comment(text: str) -> str:
    lines = []
    for line in text.splitlines():
        line = line.strip()
        line = re.sub(r"^(/\*\*?|\*/|\*|//[/!]?|#)\s?", "", line)
        line = re.sub(r"\*/$", "", line).rstrip()
        lines.append(line)
    return "\n".join(lines).strip()


def _leading_comments(node: Node) -> str | None:
    """Comment block immediately preceding ``node`` (no blank-line gap)."""
    parts: list[str] = []
    expected_row = node.start_point[0]
    sib = node.prev_sibling
    while sib is not None and sib.type in _COMMENT_TYPES and sib.end_point[0] >= expected_row - 1:
        parts.append(_strip_comment(_text(sib)))
        expected_row = sib.start_point[0]
        sib = sib.prev_sibling
    if not parts:
        return None
    return "\n".join(reversed(parts))[:MAX_DOCSTRING] or None


def _field_text(node: Node, field: str = "name") -> str:
    return _text(node.child_by_field_name(field))


def _named_child_text(node: Node, types: tuple[str, ...]) -> str:
    for child in node.named_children:
        if child.type in types:
            return _text(child)
    return ""


def _c_declarator_name(node: Node | None) -> str:
    if node is None:
        return ""
    if node.type in ("identifier", "field_identifier", "type_identifier", "destructor_name", "operator_name"):
        return re.sub(r"\s+", "", _text(node))
    inner = node.child_by_field_name("declarator")
    if inner is not None:
        return _c_declarator_name(inner)
    for child in node.named_children:
        name = _c_declarator_name(child)
        if name:
            return name
    return ""


class _Extractor:
    def __init__(self, source: bytes):
        self.source = source
        self.result = ParseResult()
        self._seen: dict[tuple[str, str], int] = {}

    def add(self, node: Node, outer: Node, name: str, kind: str, parents: list[str], doc: str | None,
            signature: str | None = None) -> str:
        qualified = ".".join([*parents, name])
        key = (kind, qualified)
        self._seen[key] = self._seen.get(key, 0) + 1
        if self._seen[key] > 1:  # overloads / redefinitions keep distinct identities
            qualified = f"{qualified}#{self._seen[key]}"
        self.result.symbols.append(ExtractedSymbol(
            name=name, qualified_name=qualified, kind=kind,
            start_line=outer.start_point[0] + 1, end_line=node.end_point[0] + 1,
            signature=signature if signature is not None else _signature(node),
            docstring=doc, body_hash=_hash(node), parent=".".join(parents) or None))
        return qualified

    def run(self, root: Node) -> ParseResult:
        self.visit_block(root, [])
        self.result.has_errors = root.has_error
        return self.result

    def visit_block(self, node: Node, parents: list[str]) -> None:
        raise NotImplementedError


class _PythonExtractor(_Extractor):
    def _docstring(self, node: Node) -> str | None:
        body = node.child_by_field_name("body")
        if body is None or not body.named_children:
            return None
        first = body.named_children[0]
        if first.type == "expression_statement" and first.named_children and first.named_children[0].type == "string":
            raw = _text(first.named_children[0])
            return re.sub(r'^[rRbBuUfF]*("""|\'\'\'|"|\')|("""|\'\'\'|"|\')$', "", raw).strip()[:MAX_DOCSTRING] or None
        return None

    def visit_block(self, node: Node, parents: list[str], in_class: bool = False) -> None:
        for child in node.named_children:
            outer = child
            if child.type == "decorated_definition":
                inner = child.child_by_field_name("definition")
                if inner is None:
                    continue
                child = inner
            if child.type == "function_definition":
                name = _text(child.child_by_field_name("name"))
                kind = "method" if in_class else "function"
                q = self.add(child, outer, name, kind, parents, self._docstring(child))
                body = child.child_by_field_name("body")
                if body is not None:
                    self.visit_block(body, q.split("."))
            elif child.type == "class_definition":
                name = _text(child.child_by_field_name("name"))
                q = self.add(child, outer, name, "class", parents, self._docstring(child))
                body = child.child_by_field_name("body")
                if body is not None:
                    self.visit_block(body, q.split("."), in_class=True)
            elif child.type in ("import_statement", "import_from_statement"):
                self._import(child)
            elif child.type == "expression_statement" and not parents:
                self._assignment(child, parents)
            elif child.type in ("if_statement", "try_statement", "with_statement") and not parents:
                # Module-level conditional definitions/imports (e.g. TYPE_CHECKING, try/except ImportError).
                for block in child.named_children:
                    if block.type == "block":
                        self.visit_block(block, parents)
                    elif block.type in ("else_clause", "except_clause", "finally_clause", "elif_clause"):
                        for b in block.named_children:
                            if b.type == "block":
                                self.visit_block(b, parents)

    def _assignment(self, stmt: Node, parents: list[str]) -> None:
        for expr in stmt.named_children:
            if expr.type == "assignment":
                left = expr.child_by_field_name("left")
                if left is not None and left.type == "identifier":
                    self.add(expr, stmt, _text(left), "variable", parents, None,
                             signature=re.sub(r"\s+", " ", _text(expr))[:MAX_SIGNATURE])

    def _import(self, node: Node) -> None:
        line = node.start_point[0] + 1
        if node.type == "import_statement":
            for n in node.named_children:
                target = n.child_by_field_name("name") if n.type == "aliased_import" else n
                self.result.imports.append(ExtractedImport(module=_text(target), names=[], line=line))
        else:
            module = _text(node.child_by_field_name("module_name"))
            names = []
            for n in node.children_by_field_name("name"):
                target = n.child_by_field_name("name") if n.type == "aliased_import" else n
                names.append(_text(target))
            if any(c.type == "wildcard_import" for c in node.named_children):
                names.append("*")
            self.result.imports.append(ExtractedImport(module=module, names=names, line=line))


_JS_FUNCTION_VALUES = {"arrow_function", "function_expression", "function", "generator_function"}
_JS_DECLS = {
    "function_declaration": "function", "generator_function_declaration": "function",
    "class_declaration": "class", "abstract_class_declaration": "class",
    "interface_declaration": "interface", "type_alias_declaration": "type", "enum_declaration": "enum",
}


class _JsExtractor(_Extractor):
    def visit_block(self, node: Node, parents: list[str]) -> None:
        for child in node.named_children:
            self._statement(child, child, parents)

    def _statement(self, child: Node, outer: Node, parents: list[str]) -> None:
        t = child.type
        if t == "export_statement":
            decl = child.child_by_field_name("declaration")
            if decl is not None:
                self._statement(decl, child, parents)
            elif child.child_by_field_name("source") is not None:
                self._import_from(child, kind="reexport")
            else:
                value = child.child_by_field_name("value")
                if value is not None and value.type in ("class", "function_expression", "arrow_function"):
                    name = _text(value.child_by_field_name("name")) or "default"
                    kind = "class" if value.type == "class" else "function"
                    self.add(value, child, name, kind, parents, _leading_comments(outer))
        elif t in _JS_DECLS:
            name = _text(child.child_by_field_name("name"))
            if not name:
                return
            kind = _JS_DECLS[t]
            q = self.add(child, outer, name, kind, parents, _leading_comments(outer))
            if kind == "class":
                body = child.child_by_field_name("body")
                if body is not None:
                    self._class_body(body, q.split("."))
        elif t in ("lexical_declaration", "variable_declaration") and not parents:
            for decl in child.named_children:
                if decl.type != "variable_declarator":
                    continue
                name_node = decl.child_by_field_name("name")
                if name_node is None or name_node.type != "identifier":
                    continue
                value = decl.child_by_field_name("value")
                if value is not None and value.type in _JS_FUNCTION_VALUES:
                    sig = f"{_text(name_node)} = {_signature(value)}"[:MAX_SIGNATURE]
                    self.add(value, outer, _text(name_node), "function", parents, _leading_comments(outer),
                             signature=sig)
                elif value is not None and value.type == "class":
                    self.add(value, outer, _text(name_node), "class", parents, _leading_comments(outer))
                else:
                    self.add(decl, outer, _text(name_node), "variable", parents, _leading_comments(outer),
                             signature=re.sub(r"\s+", " ", _text(child))[:MAX_SIGNATURE])
                if value is not None and value.type == "call_expression":
                    self._require(value)
        elif t == "import_statement":
            self._import_from(child)
        elif t == "expression_statement" and not parents:
            for c in child.named_children:
                if c.type == "call_expression":
                    self._require(c)

    def _class_body(self, body: Node, parents: list[str]) -> None:
        for member in body.named_children:
            if member.type in ("method_definition", "abstract_method_signature", "method_signature"):
                name = _text(member.child_by_field_name("name"))
                if name:
                    self.add(member, member, name, "method", parents, _leading_comments(member))

    def _import_from(self, node: Node, kind: str = "import") -> None:
        source = node.child_by_field_name("source")
        if source is None:
            return
        module = _text(source).strip("'\"`")
        names: list[str] = []
        for n in _walk(node):
            if n.type == "import_specifier" or n.type == "export_specifier":
                nm = n.child_by_field_name("name")
                if nm is not None:
                    names.append(_text(nm))
            elif n.type == "namespace_import":
                names.append("*")
            elif n.type == "import_clause":
                for c in n.named_children:
                    if c.type == "identifier":
                        names.append(_text(c))
        self.result.imports.append(ExtractedImport(module=module, names=names, line=node.start_point[0] + 1,
                                                   kind=kind))

    def _require(self, call: Node) -> None:
        fn = call.child_by_field_name("function")
        args = call.child_by_field_name("arguments")
        if fn is None or _text(fn) != "require" or args is None or not args.named_children:
            return
        arg = args.named_children[0]
        if arg.type == "string":
            self.result.imports.append(ExtractedImport(module=_text(arg).strip("'\"`"), names=[],
                                                       line=call.start_point[0] + 1, kind="require"))


class _GoExtractor(_Extractor):
    def visit_block(self, node: Node, parents: list[str]) -> None:
        for child in node.named_children:
            doc = _leading_comments(child)
            if child.type == "function_declaration":
                self.add(child, child, _text(child.child_by_field_name("name")), "function", [], doc)
            elif child.type == "method_declaration":
                receiver = child.child_by_field_name("receiver")
                recv_type = ""
                for n in _walk(receiver) if receiver is not None else []:
                    if n.type == "type_identifier":
                        recv_type = _text(n)
                        break
                self.add(child, child, _text(child.child_by_field_name("name")), "method",
                         [recv_type] if recv_type else [], doc)
            elif child.type == "type_declaration":
                for spec in child.named_children:
                    if spec.type not in ("type_spec", "type_alias"):
                        continue
                    typ = spec.child_by_field_name("type")
                    kind = {"struct_type": "struct", "interface_type": "interface"}.get(
                        typ.type if typ is not None else "", "type")
                    self.add(spec, child, _text(spec.child_by_field_name("name")), kind, [],
                             doc or _leading_comments(spec),
                             signature=re.sub(r"\s+", " ", "type " + _text(spec))[:MAX_SIGNATURE])
            elif child.type in ("const_declaration", "var_declaration"):
                for spec in _walk(child):
                    if spec.type in ("const_spec", "var_spec"):
                        for nm in spec.children_by_field_name("name"):
                            self.add(spec, child, _text(nm), "variable", [], doc,
                                     signature=re.sub(r"\s+", " ", _text(spec))[:MAX_SIGNATURE])
            elif child.type == "import_declaration":
                for spec in _walk(child):
                    if spec.type == "import_spec":
                        path = _text(spec.child_by_field_name("path")).strip('"`')
                        alias = spec.child_by_field_name("name")
                        self.result.imports.append(ExtractedImport(
                            module=path, names=[_text(alias)] if alias is not None else [],
                            line=spec.start_point[0] + 1))


def _walk(node: Node) -> Iterator[Node]:
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.named_children))


_JAVA_TYPES = {
    "class_declaration": "class",
    "interface_declaration": "interface",
    "enum_declaration": "enum",
    "record_declaration": "class",
    "annotation_type_declaration": "interface",
}


class _JavaExtractor(_Extractor):
    def visit_block(self, node: Node, parents: list[str]) -> None:
        for child in node.named_children:
            self._decl(child, parents)

    def _decl(self, child: Node, parents: list[str]) -> None:
        if child.type in _JAVA_TYPES:
            name = _field_text(child)
            if not name:
                return
            kind = _JAVA_TYPES[child.type]
            q = self.add(child, child, name, kind, parents, _leading_comments(child))
            body = child.child_by_field_name("body")
            if body is not None:
                self._type_body(body, q.split("."))
        elif child.type == "import_declaration":
            self._import(child)

    def _type_body(self, body: Node, parents: list[str]) -> None:
        for member in body.named_children:
            if member.type in _JAVA_TYPES:
                self._decl(member, parents)
            elif member.type == "method_declaration":
                name = _field_text(member)
                if name:
                    self.add(member, member, name, "method", parents, _leading_comments(member))
            elif member.type == "constructor_declaration":
                name = _field_text(member)
                if name:
                    self.add(member, member, name, "method", parents, _leading_comments(member),
                             signature=_signature(member, "constructor_body"))
            elif member.type == "field_declaration":
                doc = _leading_comments(member)
                sig = re.sub(r"\s+", " ", _text(member))[:MAX_SIGNATURE]
                for decl in member.named_children:
                    if decl.type == "variable_declarator":
                        name = _field_text(decl)
                        if name:
                            self.add(decl, member, name, "variable", parents, doc, signature=sig)
            elif member.type == "enum_body_declarations":
                self._type_body(member, parents)

    def _import(self, node: Node) -> None:
        target = None
        wildcard = False
        for child in node.named_children:
            if child.type in ("scoped_identifier", "identifier"):
                target = _text(child)
            elif child.type == "asterisk":
                wildcard = True
        if not target:
            return
        names = ["*"] if wildcard else [target.rsplit(".", 1)[-1]]
        self.result.imports.append(ExtractedImport(
            module=target, names=names, line=node.start_point[0] + 1,
            kind="static" if any(c.type == "static" for c in node.children) else "import"))


class _RustExtractor(_Extractor):
    def visit_block(self, node: Node, parents: list[str], methods: bool = False) -> None:
        for child in node.named_children:
            self._item(child, parents, methods)

    def _item(self, child: Node, parents: list[str], methods: bool = False) -> None:
        t = child.type
        doc = _leading_comments(child)
        if t in ("function_item", "function_signature_item"):
            name = _field_text(child)
            if name:
                kind = "method" if methods else "function"
                self.add(child, child, name, kind, parents, doc)
        elif t == "struct_item":
            name = _field_text(child)
            if name:
                self.add(child, child, name, "struct", parents, doc)
        elif t == "enum_item":
            name = _field_text(child)
            if name:
                self.add(child, child, name, "enum", parents, doc)
        elif t == "trait_item":
            name = _field_text(child)
            if not name:
                return
            q = self.add(child, child, name, "interface", parents, doc)
            body = child.child_by_field_name("body")
            if body is not None:
                self.visit_block(body, q.split("."), methods=True)
        elif t == "impl_item":
            recv = _rust_type_name(child.child_by_field_name("type"))
            body = child.child_by_field_name("body")
            if body is not None and recv:
                self.visit_block(body, [*parents, recv] if parents else [recv], methods=True)
        elif t == "type_item":
            name = _field_text(child)
            if name:
                self.add(child, child, name, "type", parents, doc,
                         signature=re.sub(r"\s+", " ", _text(child))[:MAX_SIGNATURE])
        elif t in ("const_item", "static_item"):
            name = _field_text(child)
            if name:
                self.add(child, child, name, "variable", parents, doc,
                         signature=re.sub(r"\s+", " ", _text(child))[:MAX_SIGNATURE])
        elif t == "mod_item":
            name = _field_text(child)
            body = child.child_by_field_name("body")
            if body is not None and name:
                self.visit_block(body, [*parents, name], methods=False)
            elif name:
                self.result.imports.append(ExtractedImport(
                    module=name, names=[], line=child.start_point[0] + 1, kind="mod"))
        elif t == "use_declaration":
            self._use(child)

    def _use(self, node: Node) -> None:
        arg = node.child_by_field_name("argument")
        if arg is None:
            return
        line = node.start_point[0] + 1
        for module, names in _rust_use_paths(arg):
            self.result.imports.append(ExtractedImport(module=module, names=names, line=line))


def _rust_type_name(node: Node | None) -> str:
    if node is None:
        return ""
    if node.type == "type_identifier":
        return _text(node)
    for n in _walk(node):
        if n.type == "type_identifier":
            return _text(n)
    return ""


def _rust_use_paths(node: Node, prefix: str = "") -> list[tuple[str, list[str]]]:
    """Flatten a Rust ``use`` tree into (module, names) pairs."""
    t = node.type
    if t in ("identifier", "crate", "super", "self"):
        path = f"{prefix}::{_text(node)}" if prefix else _text(node)
        return [(path, [path.rsplit("::", 1)[-1]])]
    if t == "scoped_identifier":
        path = _text(node).replace(" ", "")
        if prefix:
            path = f"{prefix}::{path}"
        return [(path, [path.rsplit("::", 1)[-1]])]
    if t == "use_as_clause":
        inner = node.child_by_field_name("path") or (node.named_children[0] if node.named_children else None)
        alias = node.child_by_field_name("alias")
        pairs = _rust_use_paths(inner, prefix) if inner is not None else []
        if alias is not None and pairs:
            module, _ = pairs[0]
            return [(module, [_text(alias)])]
        return pairs
    if t == "use_wildcard":
        inner = node.named_children[0] if node.named_children else None
        if inner is None:
            return [(prefix, ["*"])] if prefix else []
        module = _text(inner).replace(" ", "")
        if prefix:
            module = f"{prefix}::{module}"
        return [(module, ["*"])]
    if t == "scoped_use_list":
        path_node = node.child_by_field_name("path")
        list_node = node.child_by_field_name("list")
        path = _text(path_node).replace(" ", "") if path_node is not None else prefix
        if prefix and path:
            path = f"{prefix}::{path}"
        elif prefix:
            path = prefix
        if list_node is None:
            return [(path, [])] if path else []
        return _rust_use_paths(list_node, path)
    if t == "use_list":
        out: list[tuple[str, list[str]]] = []
        for child in node.named_children:
            out.extend(_rust_use_paths(child, prefix))
        return out
    text = _text(node).replace(" ", "")
    if prefix and text:
        text = f"{prefix}::{text}"
    return [(text, [text.rsplit("::", 1)[-1]])] if text else []


def _csharp_doc(text: str | None) -> str | None:
    if not text:
        return None
    cleaned = re.sub(r"</?[^>]+>", "", text)
    cleaned = re.sub(r"[ \t]+", " ", cleaned).strip()
    return cleaned[:MAX_DOCSTRING] or None


_CSHARP_TYPES = {
    "class_declaration": "class",
    "interface_declaration": "interface",
    "enum_declaration": "enum",
    "record_declaration": "class",
    "struct_declaration": "struct",
}


class _CSharpExtractor(_Extractor):
    def visit_block(self, node: Node, parents: list[str]) -> None:
        for child in node.named_children:
            self._decl(child, parents)

    def _decl(self, child: Node, parents: list[str]) -> None:
        t = child.type
        if t in ("namespace_declaration", "file_scoped_namespace_declaration"):
            body = child.child_by_field_name("body")
            self.visit_block(body if body is not None else child, parents)
        elif t in _CSHARP_TYPES:
            name = _field_text(child)
            if not name:
                return
            kind = _CSHARP_TYPES[t]
            q = self.add(child, child, name, kind, parents, _csharp_doc(_leading_comments(child)))
            body = child.child_by_field_name("body")
            if body is not None:
                self._type_body(body, q.split("."))
        elif t == "using_directive":
            self._using(child)
        elif t in ("method_declaration", "constructor_declaration", "local_function_statement"):
            name = _field_text(child)
            if name:
                kind = "method" if parents else "function"
                self.add(child, child, name, kind, parents, _csharp_doc(_leading_comments(child)))

    def _type_body(self, body: Node, parents: list[str]) -> None:
        for member in body.named_children:
            if member.type in _CSHARP_TYPES:
                self._decl(member, parents)
            elif member.type in ("method_declaration", "constructor_declaration"):
                name = _field_text(member)
                if name:
                    self.add(member, member, name, "method", parents, _csharp_doc(_leading_comments(member)))
            elif member.type in ("field_declaration", "property_declaration"):
                doc = _csharp_doc(_leading_comments(member))
                sig = re.sub(r"\s+", " ", _text(member))[:MAX_SIGNATURE]
                if member.type == "property_declaration":
                    name = _field_text(member)
                    if name:
                        self.add(member, member, name, "variable", parents, doc, signature=sig)
                    continue
                for decl in _walk(member):
                    if decl.type == "variable_declarator":
                        name = _field_text(decl)
                        if name:
                            self.add(decl, member, name, "variable", parents, doc, signature=sig)

    def _using(self, node: Node) -> None:
        alias = node.child_by_field_name("name")
        target = None
        for child in node.named_children:
            if child.type in ("qualified_name", "identifier") and child is not alias:
                target = child
        if target is None:
            return
        module = _text(target)
        names = [_text(alias)] if alias is not None else [module.rsplit(".", 1)[-1]]
        kind = "static" if any(c.type == "static" for c in node.children) else "import"
        self.result.imports.append(ExtractedImport(
            module=module, names=names, line=node.start_point[0] + 1, kind=kind))


class _KotlinExtractor(_Extractor):
    def visit_block(self, node: Node, parents: list[str]) -> None:
        for child in node.named_children:
            if child.type == "ERROR" or (child.has_error and child.type not in (
                    "class_declaration", "object_declaration", "function_declaration",
                    "property_declaration", "import", "companion_object")):
                self._recover(child, parents)
            else:
                self._decl(child, parents)

    def _recover(self, node: Node, parents: list[str]) -> None:
        """Recover declarations from a Kotlin ERROR node, including one-line class bodies."""
        scopes = [list(parents)]
        pending: str | None = None
        opened: str | None = None
        for child in node.children:
            if child.type == "ERROR":
                self._recover(child, scopes[-1])
            elif child.type in ("class", "interface", "object"):
                pending = "interface" if child.type == "interface" else "class"
            elif child.type == "identifier" and pending:
                kind = pending
                pending = None
                name = _text(child)
                qualified = self.add(child, child, name, kind, scopes[-1], None)
                opened = qualified
            elif child.type == "{":
                if opened:
                    scopes.append(opened.split("."))
                    opened = None
            elif child.type == "}":
                if len(scopes) > 1:
                    scopes.pop()
            elif child.type == "function_declaration":
                self._decl(child, scopes[-1])
            elif child.is_named and child.type not in ("identifier", "class_body", "function_body", "block"):
                self._decl(child, scopes[-1])

    def _decl(self, child: Node, parents: list[str]) -> None:
        t = child.type
        if t == "class_declaration":
            name = _field_text(child) or _named_child_text(child, ("identifier",))
            if not name:
                return
            kind = "class"
            if any(c.type == "interface" for c in child.children):
                kind = "interface"
            elif any(c.type == "modifiers" and "enum" in _text(c) for c in child.children):
                kind = "enum"
            q = self.add(child, child, name, kind, parents, _leading_comments(child))
            body = child.child_by_field_name("body") or next(
                (c for c in child.named_children if c.type in ("class_body", "enum_class_body")), None)
            if body is not None:
                self._type_body(body, q.split("."))
        elif t == "object_declaration":
            name = _field_text(child) or _named_child_text(child, ("identifier",))
            if not name:
                return
            q = self.add(child, child, name, "class", parents, _leading_comments(child))
            body = next((c for c in child.named_children if c.type == "class_body"), None)
            if body is not None:
                self._type_body(body, q.split("."))
        elif t == "function_declaration":
            name = _field_text(child) or _named_child_text(child, ("identifier",))
            if name:
                self.add(child, child, name, "method" if parents else "function", parents, _leading_comments(child))
        elif t == "property_declaration":
            name = _named_child_text(child, ("variable_declaration",))
            if not name:
                decl = next((c for c in child.named_children if c.type == "variable_declaration"), None)
                name = _named_child_text(decl, ("identifier",)) if decl is not None else ""
            if name:
                self.add(child, child, name, "variable", parents, _leading_comments(child),
                         signature=re.sub(r"\s+", " ", _text(child))[:MAX_SIGNATURE])
        elif t == "import":
            target = _named_child_text(child, ("qualified_identifier", "identifier"))
            if target:
                wildcard = any(c.type == "*" for c in child.children)
                module = f"{target}.*" if wildcard else target
                names = ["*"] if wildcard else [target.rsplit(".", 1)[-1]]
                self.result.imports.append(ExtractedImport(
                    module=module, names=names, line=child.start_point[0] + 1))

    def _type_body(self, body: Node, parents: list[str]) -> None:
        for member in body.named_children:
            if member.type == "ERROR":
                self._recover(member, parents)
            elif member.type == "companion_object":
                nested = next((c for c in member.named_children if c.type == "class_body"), None)
                if nested is not None:
                    self._type_body(nested, parents)
            else:
                self._decl(member, parents)


class _RubyExtractor(_Extractor):
    def visit_block(self, node: Node, parents: list[str]) -> None:
        for child in node.named_children:
            self._decl(child, parents)

    def _decl(self, child: Node, parents: list[str]) -> None:
        t = child.type
        if t in ("class", "module"):
            name = _field_text(child) or _named_child_text(child, ("constant", "scope_resolution"))
            if not name:
                return
            kind = "class" if t == "class" else "interface"
            q = self.add(child, child, name, kind, parents, _leading_comments(child))
            body = child.child_by_field_name("body")
            if body is not None:
                self.visit_block(body, q.split("."))
        elif t in ("method", "singleton_method"):
            name = _field_text(child) or _named_child_text(child, ("identifier",))
            if name:
                self.add(child, child, name, "method" if parents else "function", parents, _leading_comments(child))
        elif t == "assignment":
            left = child.child_by_field_name("left")
            if left is not None and left.type == "constant":
                self.add(child, child, _text(left), "variable", parents, _leading_comments(child),
                         signature=re.sub(r"\s+", " ", _text(child))[:MAX_SIGNATURE])
        elif t == "call":
            self._require(child)

    def _require(self, node: Node) -> None:
        method = node.child_by_field_name("method") or (node.named_children[0] if node.named_children else None)
        if method is None or _text(method) not in ("require", "require_relative"):
            return
        arg = None
        args = node.child_by_field_name("arguments")
        if args is not None:
            arg = next((c for c in args.named_children if c.type == "string"), None)
        if arg is None:
            return
        content = next((c for c in arg.named_children if c.type == "string_content"), None)
        module = _text(content) if content is not None else _text(arg).strip("\"'")
        if module:
            self.result.imports.append(ExtractedImport(
                module=module, names=[], line=node.start_point[0] + 1,
                kind="relative" if _text(method) == "require_relative" else "import"))


class _CFamilyExtractor(_Extractor):
    def visit_block(self, node: Node, parents: list[str]) -> None:
        for child in node.named_children:
            self._decl(child, parents)

    def _decl(self, child: Node, parents: list[str]) -> None:
        t = child.type
        if t == "namespace_definition":
            name = _field_text(child) or _named_child_text(child, ("namespace_identifier", "identifier"))
            body = child.child_by_field_name("body")
            if body is not None:
                self.visit_block(body, [*parents, name] if name else parents)
        elif t in ("class_specifier", "struct_specifier", "union_specifier", "enum_specifier"):
            name = _field_text(child) or _named_child_text(child, ("type_identifier",))
            if not name:
                return
            kind = {"class_specifier": "class", "struct_specifier": "struct",
                    "union_specifier": "struct", "enum_specifier": "enum"}[t]
            q = self.add(child, child, name, kind, parents, _leading_comments(child))
            body = child.child_by_field_name("body")
            if body is not None and t in ("class_specifier", "struct_specifier"):
                self._type_body(body, q.split("."))
        elif t == "function_definition":
            self._function(child, parents)
        elif t == "declaration":
            self._declaration(child, parents)
        elif t == "type_definition":
            name = _c_declarator_name(child.child_by_field_name("declarator"))
            if name:
                self.add(child, child, name, "type", parents, _leading_comments(child),
                         signature=re.sub(r"\s+", " ", _text(child))[:MAX_SIGNATURE])
        elif t == "preproc_include":
            self._include(child)
        elif t in ("linkage_specification", "declaration_list", "field_declaration_list"):
            self.visit_block(child, parents)

    def _type_body(self, body: Node, parents: list[str]) -> None:
        for member in body.named_children:
            if member.type in ("function_definition", "declaration"):
                if _c_function_declarator(member) is not None:
                    name = _c_declarator_name(member.child_by_field_name("declarator"))
                    if name:
                        self.add(member, member, name, "method", parents, _leading_comments(member))
            elif member.type == "field_declaration":
                name = _c_declarator_name(member.child_by_field_name("declarator")) or _named_child_text(
                    member, ("field_identifier", "identifier"))
                if not name:
                    continue
                if _c_function_declarator(member) is not None:
                    self.add(member, member, name, "method", parents, _leading_comments(member))
                else:
                    self.add(member, member, name, "variable", parents, _leading_comments(member),
                             signature=re.sub(r"\s+", " ", _text(member))[:MAX_SIGNATURE])
            elif member.type in ("class_specifier", "struct_specifier", "enum_specifier"):
                self._decl(member, parents)

    def _function(self, node: Node, parents: list[str]) -> None:
        declarator = node.child_by_field_name("declarator")
        qualified = None
        if declarator is not None:
            qualified = next((n for n in _walk(declarator) if n.type == "qualified_identifier"), None)
        if qualified is not None:
            parts = [p for p in _text(qualified).replace(" ", "").split("::") if p]
            if len(parts) >= 2:
                owner = parts[:-1]
                if parents and owner[:len(parents)] != parents:
                    owner = [*parents, *owner]
                self.add(node, node, parts[-1], "method", owner, _leading_comments(node))
                return
        name = _c_declarator_name(declarator)
        if name:
            self.add(node, node, name, "method" if parents else "function", parents, _leading_comments(node))

    def _declaration(self, node: Node, parents: list[str]) -> None:
        if _c_function_declarator(node) is None:
            return
        name = _c_declarator_name(node.child_by_field_name("declarator"))
        if name:
            self.add(node, node, name, "method" if parents else "function", parents, _leading_comments(node))

    def _include(self, node: Node) -> None:
        path_node = node.child_by_field_name("path")
        if path_node is None:
            return
        raw = _text(path_node)
        module = raw.strip('"<>')
        if not module:
            return
        kind = "system" if raw.startswith("<") else "include"
        self.result.imports.append(ExtractedImport(
            module=module, names=[], line=node.start_point[0] + 1, kind=kind))


_EXTRACTORS: dict[str, type[_Extractor]] = {
    "python": _PythonExtractor,
    "javascript": _JsExtractor,
    "typescript": _JsExtractor,
    "tsx": _JsExtractor,
    "go": _GoExtractor,
    "java": _JavaExtractor,
    "rust": _RustExtractor,
    "csharp": _CSharpExtractor,
    "kotlin": _KotlinExtractor,
    "ruby": _RubyExtractor,
    "c": _CFamilyExtractor,
    "cpp": _CFamilyExtractor,
}


def _c_function_declarator(node: Node) -> Node | None:
    """Return the function declarator for a real function, not a function pointer."""
    for item in _walk(node):
        if item.type != "function_declarator":
            continue
        inner = item.child_by_field_name("declarator")
        if inner is not None and inner.type == "parenthesized_declarator":
            return None
        return item
    return None


def parse_source(language: str, source: str | bytes) -> ParseResult:
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError(f"unsupported language: {language}")
    data = source.encode("utf-8") if isinstance(source, str) else source
    tree = get_parser(language).parse(data)
    return _EXTRACTORS[language](data).run(tree.root_node)
