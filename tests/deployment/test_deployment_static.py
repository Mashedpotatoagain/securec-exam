"""Static checks of the deployment files.

Run from the repository root::

    .venv\\Scripts\\python.exe -m pytest tests/deployment -p no:cacheprovider

What this is, and is not
------------------------
Everything here READS files: the Compose files, the nginx configuration, the
Dockerfiles, the shell scripts, ``.env.example`` and the workflows. Nothing is
started and no container runtime is needed. A pass means the files agree with
each other and with the rules in ``docs/DEPLOYMENT_VALIDATION.md``. It does not
mean that Docker, Compose or nginx accept them: that is what
``scripts/deploy/validate-deployment.sh`` is for, on a container host.

YAML
----
PyYAML is used when it is installed. The development environment does not
have it, so this module carries a small reader for the subset of YAML these
files use (block mappings and sequences, anchors, aliases, merge keys,
one-line flow collections, block scalars). It is conservative: anything
outside that subset raises an error instead of being guessed at. When PyYAML
is present, ``test_conservative_reader_agrees_with_pyyaml`` compares the two.
"""

from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

try:  # optional; see the module documentation
    import yaml as _pyyaml
except ImportError:  # pragma: no cover - depends on the environment
    _pyyaml = None

ROOT = Path(__file__).resolve().parents[2]
INFRA = ROOT / "infrastructure"
PROD_COMPOSE = INFRA / "deployment" / "docker-compose.prod.yml"
WORKER_COMPOSE = INFRA / "deployment" / "docker-compose.worker.yml"
DEV_COMPOSE = ROOT / "docker-compose.yml"
PROMETHEUS = INFRA / "deployment" / "prometheus.yml"
NGINX_CONF = INFRA / "nginx" / "nginx.conf"
ADMIN_STATIC_CONF = INFRA / "nginx" / "admin-static.conf"
ADMIN_DEV_CONF = INFRA / "nginx" / "admin-dev.conf"
BACKEND_DOCKERFILE = INFRA / "docker" / "backend.Dockerfile"
WORKER_DOCKERFILE = INFRA / "docker" / "worker.Dockerfile"
ADMIN_DOCKERFILE = INFRA / "docker" / "admin-web.Dockerfile"
ISOLATE_CONF = INFRA / "docker" / "isolate.conf"
WORKER_ENTRYPOINT = INFRA / "docker" / "worker-entrypoint.sh"
BACKUP_SH = INFRA / "backup" / "backup.sh"
RESTORE_SH = INFRA / "backup" / "restore.sh"
VALIDATE_SH = ROOT / "scripts" / "deploy" / "validate-deployment.sh"
ENV_EXAMPLE = ROOT / ".env.example"
DOCKERIGNORE = ROOT / ".dockerignore"
WORKFLOWS = ROOT / ".github" / "workflows"
BACKEND = ROOT / "services" / "backend"
WORKER = ROOT / "services" / "execution-worker"
VALIDATION_DOC = ROOT / "docs" / "DEPLOYMENT_VALIDATION.md"

PRODUCTION_COMPOSE_FILES = [PROD_COMPOSE, WORKER_COMPOSE]
ALL_COMPOSE_FILES = [PROD_COMPOSE, WORKER_COMPOSE, DEV_COMPOSE]
DOCKERFILES = [BACKEND_DOCKERFILE, WORKER_DOCKERFILE, ADMIN_DOCKERFILE]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


# =============================================================================
# A conservative reader for the YAML subset used by the deployment files
# =============================================================================


class YamlSubsetError(ValueError):
    """The text uses YAML that this reader refuses to guess about."""


_BOOL = {"true": True, "false": False, "yes": True, "no": False, "on": True, "off": False}
_INT = re.compile(r"^[-+]?(0|[1-9][0-9]*)$")
_FLOAT = re.compile(r"^[-+]?[0-9]+\.[0-9]+$")
_ANCHOR = re.compile(r"^&([A-Za-z0-9_-]+)(?:\s+|$)")
_ALIAS = re.compile(r"^\*([A-Za-z0-9_-]+)$")


def _plain(text: str) -> Any:
    """Resolve an unquoted scalar the way YAML 1.1 (and PyYAML) does."""
    if text in ("", "~", "null", "Null", "NULL"):
        return None
    if text.lower() in _BOOL and text in (text.lower(), text.capitalize(), text.upper()):
        return _BOOL[text.lower()]
    if _INT.match(text):
        return int(text)
    if _FLOAT.match(text):
        return float(text)
    return text


def _strip_comment(text: str) -> str:
    """Remove a trailing comment: a '#' at the start or after white space, outside quotes."""
    quote = ""
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            # A quote opens a quoted scalar only where a scalar can start.
            before = text[:index].rstrip()
            if not before or before[-1] in ":-,[{":
                quote = char
        elif char == "#" and (index == 0 or text[index - 1] in " \t"):
            return text[:index].rstrip()
    return text.rstrip()


class _Flow:
    """Recursive-descent reader for a flow collection written on one line."""

    def __init__(self, text: str, anchors: dict[str, Any]) -> None:
        self.text = text
        self.pos = 0
        self.anchors = anchors

    def _space(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos] in " \t":
            self.pos += 1

    def _quoted(self) -> str:
        quote = self.text[self.pos]
        self.pos += 1
        out: list[str] = []
        while True:
            if self.pos >= len(self.text):
                raise YamlSubsetError(f"unterminated quoted scalar in: {self.text}")
            char = self.text[self.pos]
            if quote == '"' and char == "\\":
                following = self.text[self.pos + 1 : self.pos + 2]
                escapes = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "/": "/", "0": "\0"}
                if following not in escapes:
                    raise YamlSubsetError(f"escape \\{following} is not supported")
                out.append(escapes[following])
                self.pos += 2
            elif char == quote:
                if quote == "'" and self.text[self.pos + 1 : self.pos + 2] == "'":
                    out.append("'")
                    self.pos += 2
                else:
                    self.pos += 1
                    return "".join(out)
            else:
                out.append(char)
                self.pos += 1

    def _plain_until(self, stops: str, key: bool) -> str:
        start = self.pos
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char in stops:
                break
            if char == ":" and key and self.text[self.pos + 1 : self.pos + 2] in ("", " ", "\t"):
                break
            self.pos += 1
        return self.text[start : self.pos].strip()

    def value(self, key: bool = False) -> Any:
        self._space()
        if self.pos >= len(self.text):
            raise YamlSubsetError(f"unexpected end of flow collection: {self.text}")
        char = self.text[self.pos]
        if char == "[":
            self.pos += 1
            items: list[Any] = []
            while True:
                self._space()
                if self.text[self.pos : self.pos + 1] == "]":
                    self.pos += 1
                    return items
                items.append(self.value())
                self._space()
                if self.text[self.pos : self.pos + 1] == ",":
                    self.pos += 1
                elif self.text[self.pos : self.pos + 1] != "]":
                    raise YamlSubsetError(f"expected ',' or ']' in: {self.text}")
        if char == "{":
            self.pos += 1
            mapping: dict[Any, Any] = {}
            while True:
                self._space()
                if self.text[self.pos : self.pos + 1] == "}":
                    self.pos += 1
                    return mapping
                name = self.value(key=True)
                self._space()
                if self.text[self.pos : self.pos + 1] != ":":
                    raise YamlSubsetError(f"expected ':' after a key in: {self.text}")
                self.pos += 1
                self._space()
                mapping[name] = None if self.text[self.pos : self.pos + 1] in (",", "}") else self.value()
                self._space()
                if self.text[self.pos : self.pos + 1] == ",":
                    self.pos += 1
                elif self.text[self.pos : self.pos + 1] != "}":
                    raise YamlSubsetError(f"expected ',' or '}}' in: {self.text}")
        if char in "\"'":
            return self._quoted()
        text = self._plain_until(",]}", key)
        alias = _ALIAS.match(text)
        if alias:
            return self.anchors[alias.group(1)]
        return _plain(text)


class _Reader:
    def __init__(self, text: str) -> None:
        if "\t" in re.sub(r"(?m)#.*$", "", text).replace("\\t", ""):
            # Tabs are legal inside scalars; these files have none, and a tab
            # used as indentation would be misread, so refuse them all.
            raise YamlSubsetError("tab characters are not supported")
        self.lines = text.split("\n")
        self.index = 0
        self.anchors: dict[str, Any] = {}

    # ----- line handling ---------------------------------------------------

    def _peek(self) -> tuple[int, str] | None:
        """The next line that carries content: (indentation, text without comment)."""
        while self.index < len(self.lines):
            raw = self.lines[self.index]
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                self.index += 1
                continue
            if stripped in ("---", "...") or stripped.startswith(("%", "--- ")):
                raise YamlSubsetError("document markers and directives are not supported")
            return len(raw) - len(raw.lstrip(" ")), _strip_comment(raw.lstrip(" "))
        return None

    # ----- values ----------------------------------------------------------

    def _scalar_or_flow(self, text: str) -> Any:
        if text[:1] in "[{":
            flow = _Flow(text, self.anchors)
            value = flow.value()
            flow._space()
            if flow.pos != len(text):
                raise YamlSubsetError(f"a flow collection must end on its own line: {text}")
            return value
        if text[:1] in "\"'":
            flow = _Flow(text, self.anchors)
            value = flow._quoted()
            if text[flow.pos :].strip():
                raise YamlSubsetError(f"unexpected text after a quoted scalar: {text}")
            return value
        if text[:1] in "!@`%" or text.startswith(("? ", "| ", "> ")):
            raise YamlSubsetError(f"unsupported scalar: {text}")
        alias = _ALIAS.match(text)
        if alias:
            if alias.group(1) not in self.anchors:
                raise YamlSubsetError(f"unknown alias *{alias.group(1)}")
            return self.anchors[alias.group(1)]
        return _plain(text)

    def _block_scalar(self, header: str, parent_indent: int) -> str:
        style, chomp = header[0], header[1:]
        if chomp not in ("", "-", "+"):
            raise YamlSubsetError(f"unsupported block scalar header: {header}")
        collected: list[str] = []
        indent: int | None = None
        while self.index < len(self.lines):
            raw = self.lines[self.index]
            if raw.strip():
                current = len(raw) - len(raw.lstrip(" "))
                if indent is None:
                    if current <= parent_indent:
                        break
                    indent = current
                if current < indent:
                    break
                collected.append(raw[indent:])
            else:
                collected.append("")
            self.index += 1
        while collected and not collected[-1]:
            collected.pop()
        if style == "|":
            body = "\n".join(collected)
        else:  # folded: single line breaks become spaces
            body = re.sub(r"(?<!\n)\n(?!\n)", " ", "\n".join(collected))
        return body if chomp == "-" else body + "\n"

    def _value(self, text: str, indent: int) -> Any:
        """The value written after 'key:' or '- ' (possibly empty), at the given indentation."""
        anchor = _ANCHOR.match(text)
        name = None
        if anchor:
            name = anchor.group(1)
            text = text[anchor.end() :].strip()
        if text[:1] in "|>" and re.match(r"^[|>][-+]?$", text):
            value: Any = self._block_scalar(text, indent)
        elif text:
            value = self._scalar_or_flow(text)
        else:
            following = self._peek()
            if following is None:
                value = None
            elif following[0] > indent:
                value = self._node(following[0])
            elif following[0] == indent and following[1].startswith("- ") or (
                following is not None and following[0] == indent and following[1] == "-"
            ):
                value = self._sequence(indent)  # a sequence at the indentation of its key
            else:
                value = None
        if name:
            self.anchors[name] = value
        return value

    def _split_key(self, text: str) -> tuple[Any, str] | None:
        """Split 'key: rest'. Returns None when the text is not a mapping entry."""
        if text[:1] in "\"'":
            flow = _Flow(text, self.anchors)
            key = flow._quoted()
            rest = text[flow.pos :]
            if not rest.startswith(":"):
                return None
            return key, rest[1:].strip()
        match = re.match(r"^([^\s:#\[\]{},&*!|>'\"%@`][^:#]*?|<<)\s*:(?:\s+(.*))?$", text)
        if not match:
            return None
        return _plain(match.group(1)) if match.group(1) != "<<" else "<<", (match.group(2) or "").strip()

    def _mapping(self, indent: int, first: tuple[Any, str] | None = None) -> dict[Any, Any]:
        entries: list[tuple[Any, Any]] = []
        if first is not None:
            entries.append((first[0], self._value(first[1], indent)))
        while True:
            line = self._peek()
            if line is None or line[0] < indent:
                break
            if line[0] > indent:
                raise YamlSubsetError(f"unexpected indentation at line {self.index + 1}: {line[1]}")
            if line[1].startswith("- ") or line[1] == "-":
                break
            pair = self._split_key(line[1])
            if pair is None:
                raise YamlSubsetError(f"expected 'key: value' at line {self.index + 1}: {line[1]}")
            self.index += 1
            entries.append((pair[0], self._value(pair[1], indent)))
        result: dict[Any, Any] = {}
        for key, value in entries:  # merge keys first, so explicit keys win
            if key == "<<":
                for source in value if isinstance(value, list) else [value]:
                    if not isinstance(source, dict):
                        raise YamlSubsetError("a merge key needs a mapping")
                    for merged_key, merged_value in source.items():
                        result.setdefault(merged_key, merged_value)
        ordered: dict[Any, Any] = {}
        for key, value in entries:
            if key != "<<":
                ordered[key] = value
        for key, value in result.items():
            ordered.setdefault(key, value)
        return ordered

    def _sequence(self, indent: int) -> list[Any]:
        items: list[Any] = []
        while True:
            line = self._peek()
            if line is None or line[0] != indent or not (line[1].startswith("- ") or line[1] == "-"):
                break
            self.index += 1
            body = line[1][1:].strip()
            child_indent = indent + (len(line[1]) - len(line[1][1:].lstrip(" ")))
            pair = self._split_key(body) if body and body[:1] not in "[{&*|>" else None
            if pair is not None:
                items.append(self._mapping(child_indent, first=pair))
            else:
                items.append(self._value(body, indent))
        return items

    def _node(self, indent: int) -> Any:
        line = self._peek()
        assert line is not None
        if line[1].startswith("- ") or line[1] == "-":
            return self._sequence(line[0])
        return self._mapping(line[0])

    def document(self) -> Any:
        line = self._peek()
        if line is None:
            return None
        value = self._node(line[0])
        if self._peek() is not None:
            raise YamlSubsetError(f"could not read past line {self.index + 1}")
        return value


def load_yaml_subset(text: str) -> Any:
    return _Reader(text).document()


def yaml_reader_name() -> str:
    return "PyYAML" if _pyyaml is not None else "the built-in conservative reader (PyYAML is not installed)"


def load_yaml(path: Path) -> Any:
    text = read(path)
    if _pyyaml is not None:
        return _pyyaml.safe_load(text)
    return load_yaml_subset(text)


# =============================================================================
# Compose helpers
# =============================================================================

_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?[-?+])([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def services(path: Path) -> dict[str, dict[str, Any]]:
    return load_yaml(path)["services"]


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def depends_on(service: dict[str, Any]) -> list[str]:
    value = service.get("depends_on")
    if value is None:
        return []
    return list(value.keys()) if isinstance(value, dict) else list(value)


def environment(service: dict[str, Any]) -> dict[str, str]:
    value = service.get("environment") or {}
    if isinstance(value, list):
        out = {}
        for item in value:
            key, _, val = str(item).partition("=")
            out[key] = val
        return out
    return {str(k): "" if v is None else str(v) for k, v in value.items()}


def parse_port(entry: Any) -> dict[str, str]:
    """Split a short-syntax port: [host_ip:][published:]target[/protocol]."""
    if isinstance(entry, dict):
        return {
            "host_ip": str(entry.get("host_ip", "")),
            "published": str(entry.get("published", "")),
            "target": str(entry.get("target", "")),
        }
    text = str(entry).split("/")[0]
    # The host address may itself be a ${VAR:-default} that contains colons.
    protected = re.sub(r"\$\{[^}]*\}", lambda m: m.group(0).replace(":", "\0"), text)
    parts = [part.replace("\0", ":") for part in protected.split(":")]
    if len(parts) == 1:
        return {"host_ip": "", "published": "", "target": parts[0]}
    if len(parts) == 2:
        return {"host_ip": "", "published": parts[0], "target": parts[1]}
    return {"host_ip": ":".join(parts[:-2]), "published": parts[-2], "target": parts[-1]}


def is_loopback_bind(host_ip: str) -> bool:
    """True for 127.0.0.1, or a variable whose default is 127.0.0.1."""
    if host_ip == "127.0.0.1":
        return True
    match = re.fullmatch(r"\$\{[A-Za-z0-9_]+:-(.*)\}", host_ip)
    return bool(match and match.group(1) == "127.0.0.1")


def volume_strings(service: dict[str, Any]) -> list[str]:
    out = []
    for entry in as_list(service.get("volumes")):
        if isinstance(entry, dict):
            out.append(f"{entry.get('source', '')}:{entry.get('target', '')}")
        else:
            out.append(str(entry))
    return out


def tmpfs_strings(service: dict[str, Any]) -> list[str]:
    return [str(entry) for entry in as_list(service.get("tmpfs"))]


def variables_in(path: Path) -> dict[str, list[tuple[str, str]]]:
    """Every ${VAR} in a Compose file (comments excluded): name -> [(operator, default)]."""
    found: dict[str, list[tuple[str, str]]] = {}
    for line in read(path).splitlines():
        code = _strip_comment(line)
        for match in _VARIABLE.finditer(code):
            name = match.group(1) or match.group(4)
            found.setdefault(name, []).append((match.group(2) or "", match.group(3) or ""))
    return found


def substitute(value: str, values: dict[str, str]) -> str:
    """Compose-style interpolation with the given values; unknown variables use their default."""

    def replace(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(4)
        operator, default = match.group(2) or "", match.group(3) or ""
        if values.get(name):
            return values[name]
        if operator in (":-", "-"):
            return default
        return ""

    return _VARIABLE.sub(replace, value)


SAMPLE_VALUES = {
    "POSTGRES_PASSWORD": "p" * 40,
    "SECUREC_SECRET_KEY": "s" * 48,
    "SECUREC_WORKER_TOKEN": "w" * 48,
    "SECUREC_INSTITUTION_NAME": "Validation College",
    "SECUREC_PUBLIC_HOST": "exam.example.edu",
    "SECUREC_INTERNAL_API_URL": "https://exam-internal.example.edu:8443",
}


# =============================================================================
# nginx helpers
# =============================================================================


class Directive:
    def __init__(self, name: str, args: list[str], line: int, block: list[Directive] | None) -> None:
        self.name = name
        self.args = args
        self.line = line
        self.block = block

    def children(self, name: str) -> list[Directive]:
        return [d for d in (self.block or []) if d.name == name]

    def __repr__(self) -> str:
        return f"{self.name} {' '.join(self.args)} (line {self.line})"


def _nginx_tokens(text: str) -> list[tuple[str, int]]:
    tokens: list[tuple[str, int]] = []
    index, line = 0, 1
    while index < len(text):
        char = text[index]
        if char == "\n":
            line += 1
            index += 1
        elif char in " \t\r":
            index += 1
        elif char == "#":
            while index < len(text) and text[index] != "\n":
                index += 1
        elif char in ";{}":
            tokens.append((char, line))
            index += 1
        elif char in "\"'":
            end = index + 1
            while text[end] != char:
                end += 2 if text[end] == "\\" else 1
            tokens.append((text[index + 1 : end], line))
            line += text.count("\n", index, end)
            index = end + 1
        else:
            end = index
            while end < len(text) and text[end] not in " \t\r\n;{}":
                end += 1
            tokens.append((text[index:end], line))
            index = end
    return tokens


def parse_nginx(path: Path) -> list[Directive]:
    tokens = _nginx_tokens(read(path))
    position = 0

    def block(depth: int) -> list[Directive]:
        nonlocal position
        out: list[Directive] = []
        while position < len(tokens):
            token, line = tokens[position]
            if token == "}":
                if depth == 0:
                    raise ValueError(f"{rel(path)}:{line}: unexpected '}}'")
                position += 1
                return out
            words: list[str] = []
            while tokens[position][0] not in (";", "{"):
                if tokens[position][0] == "}":
                    raise ValueError(f"{rel(path)}:{tokens[position][1]}: directive without ';'")
                words.append(tokens[position][0])
                position += 1
            if not words:
                raise ValueError(f"{rel(path)}:{line}: empty directive")
            terminator = tokens[position][0]
            position += 1
            out.append(Directive(words[0], words[1:], line, block(depth + 1) if terminator == "{" else None))
        if depth:
            raise ValueError(f"{rel(path)}: a block is not closed")
        return out

    return block(0)


def nginx_http(path: Path = NGINX_CONF) -> Directive:
    return next(d for d in parse_nginx(path) if d.name == "http")


def nginx_servers(path: Path = NGINX_CONF) -> list[Directive]:
    return nginx_http(path).children("server")


def listen_port(server: Directive) -> int:
    return int(server.children("listen")[0].args[0].rsplit(":", 1)[-1])


def server_on(port: int) -> Directive:
    return next(s for s in nginx_servers() if listen_port(s) == port)


def locations(server: Directive) -> dict[str, Directive]:
    return {d.args[-1]: d for d in server.children("location")}


def proxied_upstream(location: Directive) -> str | None:
    passes = location.children("proxy_pass")
    if not passes:
        return None
    return re.sub(r"^https?://", "", passes[0].args[0]).split("/")[0]


def walk(directives: list[Directive], context: str):
    for directive in directives:
        yield directive, context
        if directive.block is not None and directive.name not in ("map", "types", "geo"):
            yield from walk(directive.block, directive.name)


# Where nginx allows each directive used by these files (nginx reference
# documentation, "Context:" of each directive). A directive that is not listed
# fails the test: look it up, then add it.
NGINX_CONTEXTS = {
    "worker_processes": {"main"},
    "worker_rlimit_nofile": {"main"},
    "events": {"main"},
    "worker_connections": {"events"},
    "http": {"main"},
    "include": {"main", "events", "http", "server", "location", "upstream"},
    "default_type": {"http", "server", "location"},
    "server_tokens": {"http", "server", "location"},
    "sendfile": {"http", "server", "location"},
    "keepalive_timeout": {"http", "server", "location"},
    "log_format": {"http"},
    "access_log": {"http", "server", "location"},
    "limit_req_zone": {"http"},
    "limit_conn_zone": {"http"},
    "limit_req_status": {"http", "server", "location"},
    "limit_conn_status": {"http", "server", "location"},
    "limit_req": {"http", "server", "location"},
    "limit_conn": {"http", "server", "location"},
    "client_max_body_size": {"http", "server", "location"},
    "client_body_timeout": {"http", "server", "location"},
    "map": {"http"},
    "resolver": {"http", "server", "location", "upstream"},
    "resolver_timeout": {"http", "server", "location", "upstream"},
    "upstream": {"http"},
    "zone": {"upstream"},
    "keepalive": {"upstream"},
    "server": {"http", "upstream"},
    "listen": {"server"},
    "server_name": {"server"},
    "return": {"server", "location"},
    "http2": {"http", "server"},
    "ssl_certificate": {"http", "server"},
    "ssl_certificate_key": {"http", "server"},
    "ssl_protocols": {"http", "server"},
    "ssl_ciphers": {"http", "server"},
    "ssl_prefer_server_ciphers": {"http", "server"},
    "ssl_session_cache": {"http", "server"},
    "ssl_session_timeout": {"http", "server"},
    "ssl_session_tickets": {"http", "server"},
    "add_header": {"http", "server", "location"},
    "proxy_hide_header": {"http", "server", "location"},
    "location": {"server", "location"},
    "proxy_pass": {"location"},
    "proxy_http_version": {"http", "server", "location"},
    "proxy_connect_timeout": {"http", "server", "location"},
    "proxy_set_header": {"http", "server", "location"},
    "proxy_read_timeout": {"http", "server", "location"},
    "proxy_send_timeout": {"http", "server", "location"},
    "root": {"http", "server", "location"},
    "index": {"http", "server", "location"},
    "try_files": {"server", "location"},
}


def nginx_seconds(value: str) -> int:
    match = re.fullmatch(r"(\d+)([smhd]?)", value)
    assert match, value
    return int(match.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[match.group(2)]


def nginx_bytes(value: str) -> int:
    match = re.fullmatch(r"(\d+)([kKmMgG]?)", value)
    assert match, value
    return int(match.group(1)) * {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}[match.group(2).lower()]


# =============================================================================
# Dockerfile and .dockerignore helpers
# =============================================================================


def dockerfile_instructions(path: Path) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    pending = ""
    for raw in read(path).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        full = (pending + line).strip()
        pending = ""
        word, _, rest = full.partition(" ")
        out.append((word.upper(), rest.strip()))
    assert not pending, f"{rel(path)} ends inside a continued line"
    return out


def copy_sources(path: Path) -> list[str]:
    """Sources that COPY and ADD take from the build context."""
    sources: list[str] = []
    for word, rest in dockerfile_instructions(path):
        if word not in ("COPY", "ADD"):
            continue
        if rest.startswith("["):
            arguments = json.loads(rest)
        else:
            arguments = rest.split()
        if any(a.startswith("--from=") for a in arguments):
            continue
        arguments = [a for a in arguments if not a.startswith("--")]
        sources.extend(arguments[:-1])
    return sources


def _ignore_regex(pattern: str) -> re.Pattern[str]:
    out = ""
    parts = pattern.strip("/").split("/")
    for position, part in enumerate(parts):
        last = position == len(parts) - 1
        if part == "**":
            out += "(?:.*/)?" if not last else ".*"
            continue
        out += fnmatch.translate(part).replace(r"\Z", "").replace("(?s:", "(?:").replace(".*", "[^/]*")
        if not last:
            out += "/"
    return re.compile("^" + out + "$")


def docker_ignored(path: str) -> bool:
    """Whether .dockerignore keeps this path out of the build context (the last matching rule wins)."""
    excluded = False
    candidates = [path]
    while "/" in candidates[-1]:
        candidates.append(candidates[-1].rsplit("/", 1)[0])
    for raw in read(DOCKERIGNORE).splitlines():
        rule = raw.strip()
        if not rule or rule.startswith("#"):
            continue
        negated = rule.startswith("!")
        regex = _ignore_regex(rule.lstrip("!"))
        if negated:
            if regex.match(path):
                excluded = False
        elif any(regex.match(candidate) for candidate in candidates):
            excluded = True
    return excluded


def base_images() -> dict[str, list[str]]:
    """Every image a deployment file pulls: reference -> the files that name it."""
    found: dict[str, list[str]] = {}
    for path in DOCKERFILES:
        stages = set()
        for word, rest in dockerfile_instructions(path):
            if word == "FROM":
                parts = rest.split()
                if parts[0] not in stages:
                    found.setdefault(parts[0], []).append(rel(path))
                if len(parts) >= 3 and parts[1].upper() == "AS":
                    stages.add(parts[2])
    for path in ALL_COMPOSE_FILES:
        for service in services(path).values():
            if "image" in service and "build" not in service:
                found.setdefault(service["image"], []).append(rel(path))
    workflow = load_yaml(WORKFLOWS / "ci.yml")
    for job in workflow["jobs"].values():
        for service in (job.get("services") or {}).values():
            found.setdefault(service["image"], []).append(".github/workflows/ci.yml")
    return found


# Image references whose existence on the registry was checked, by asking the
# registry (not by pulling), on 2026-11-26. Changing a tag in a deployment file
# fails test_every_image_reference_was_checked_against_its_registry until the
# new tag has been checked the same way and added here. See
# docs/DEPLOYMENT_VALIDATION.md, "Image references".
VERIFIED_IMAGE_REFERENCES = {
    "nginx:1.30-alpine",
    "postgres:18-alpine",
    "redis:8-alpine",
    "python:3.13-slim-bookworm",
    "node:24-bookworm-slim",
    "debian:bookworm-slim",
    "prom/prometheus:v3.5.0",
    "prom/blackbox-exporter:v0.27.0",
    "quay.io/prometheuscommunity/postgres-exporter:v0.17.1",
    "oliver006/redis_exporter:v1.74.0",
}

# What each image's health check may call: programs known to be in that image.
HEALTHCHECK_PROGRAMS = {
    "postgres": {"pg_isready"},
    "redis": {"redis-cli", "grep"},
    "nginx": {"curl"},  # the "-alpine" variant; "-alpine-slim" has no curl
    "backend": {"python"},
}


# =============================================================================
# The reader itself
# =============================================================================


def test_conservative_reader_handles_anchors_aliases_and_merge_keys():
    document = load_yaml_subset(
        "x-base: &base\n"
        "  image: demo:1   # comment\n"
        "  environment: &env\n"
        "    A: \"1\"\n"
        "    B: ${B:?required}\n"
        "services:\n"
        "  one:\n"
        "    <<: *base\n"
        "    environment:\n"
        "      <<: *env\n"
        "      C: x\n"
        "    networks: [app, data]\n"
        "  two:\n"
        "    image: other\n"
        "    ports:\n"
        "      - \"443:443\"\n"
        "      - \"${BIND:-127.0.0.1}:8443:8443\"\n"
        "    depends_on:\n"
        "    - one\n"
        "volumes:\n"
        "  data:\n"
        "networks:\n"
        "  edge: {}\n"
    )
    assert document["services"]["one"] == {
        "environment": {"C": "x", "A": "1", "B": "${B:?required}"},
        "networks": ["app", "data"],
        "image": "demo:1",
    }
    assert document["services"]["two"]["ports"] == ["443:443", "${BIND:-127.0.0.1}:8443:8443"]
    assert document["services"]["two"]["depends_on"] == ["one"]
    assert document["volumes"] == {"data": None}
    assert document["networks"] == {"edge": {}}


def test_conservative_reader_handles_flow_and_block_scalars():
    document = load_yaml_subset(
        "on:\n"
        "  push:\n"
        "    tags: [\"v*\"]\n"
        "jobs:\n"
        "  a:\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "      - name: Two lines\n"
        "        run: |\n"
        "          echo one   # kept: not a YAML comment here\n"
        "          echo two\n"
        "      - run: >-\n"
        "          docker run\n"
        "          --rm image\n"
        "    matrix:\n"
        "      include:\n"
        "        - { name: Windows (NSIS), os: windows-latest, script: package:win }\n"
        "    test: [\"CMD\", \"python\", \"-c\", \"print('a, b: c')\"]\n"
    )
    assert document[True]["push"]["tags"] == ["v*"]  # YAML 1.1 reads the key "on" as a boolean
    steps = document["jobs"]["a"]["steps"]
    assert steps[0] == {"uses": "actions/checkout@v4"}
    assert steps[1]["run"] == "echo one   # kept: not a YAML comment here\necho two\n"
    assert steps[2]["run"] == "docker run --rm image"
    assert document["jobs"]["a"]["matrix"]["include"] == [
        {"name": "Windows (NSIS)", "os": "windows-latest", "script": "package:win"}
    ]
    assert document["jobs"]["a"]["test"] == ["CMD", "python", "-c", "print('a, b: c')"]


def test_conservative_reader_refuses_what_it_does_not_understand():
    for text in ("a: !!python/object x\n", "a:\n\t- b\n", "--- \na: 1\n", "a: [1,\n  2]\n"):
        with pytest.raises(YamlSubsetError):
            load_yaml_subset(text)


YAML_FILES = [PROD_COMPOSE, WORKER_COMPOSE, DEV_COMPOSE, PROMETHEUS, WORKFLOWS / "ci.yml", WORKFLOWS / "package.yml"]


@pytest.mark.parametrize("path", YAML_FILES, ids=rel)
def test_yaml_files_are_readable_by_the_conservative_reader(path):
    assert isinstance(load_yaml_subset(read(path)), dict)


@pytest.mark.parametrize("path", YAML_FILES, ids=rel)
def test_conservative_reader_agrees_with_pyyaml(path):
    if _pyyaml is None:
        pytest.skip("PyYAML is not installed here; the conservative reader was used on its own")
    assert load_yaml_subset(read(path)) == _pyyaml.safe_load(read(path))


# =============================================================================
# Published ports
# =============================================================================


def test_only_the_proxy_publishes_ports_to_other_machines():
    """In the server stack nothing but the proxy may publish; anything else must be bound to loopback."""
    for name, service in services(PROD_COMPOSE).items():
        for entry in as_list(service.get("ports")):
            port = parse_port(entry)
            if name == "proxy":
                continue
            assert port["host_ip"] == "127.0.0.1", f"{name} publishes {entry} on every interface"


def test_proxy_publishes_80_and_443_and_the_worker_listener_on_a_chosen_address():
    ports = [parse_port(entry) for entry in services(PROD_COMPOSE)["proxy"]["ports"]]
    public = {(p["published"], p["target"]) for p in ports if not p["host_ip"]}
    assert public == {("443", "443"), ("80", "80")}
    bound = [p for p in ports if p["host_ip"]]
    assert [(p["published"], p["target"]) for p in bound] == [("8443", "8443")]
    assert is_loopback_bind(bound[0]["host_ip"]), "the worker listener must default to 127.0.0.1"


@pytest.mark.parametrize("path", PRODUCTION_COMPOSE_FILES, ids=rel)
def test_database_and_redis_ports_are_never_published(path):
    for name, service in services(path).items():
        for entry in as_list(service.get("ports")):
            port = parse_port(entry)
            assert port["target"] not in ("5432", "6379"), f"{name} publishes {entry}"
            assert port["published"] not in ("5432", "6379"), f"{name} publishes {entry}"
    for name in ("db", "redis"):
        if name in services(path):
            assert "ports" not in services(path)[name], f"{name} must publish nothing"
            assert services(path)[name].get("network_mode") is None


def test_backend_listeners_are_not_published_directly():
    """The API (8000), the worker API (8100) and the portal (8080) are reached through the proxy only."""
    for name in ("api", "scheduler", "internal", "admin-web"):
        assert "ports" not in services(PROD_COMPOSE)[name], f"{name} must publish nothing"


def test_worker_stack_publishes_no_ports():
    for name, service in services(WORKER_COMPOSE).items():
        assert "ports" not in service, f"{name} publishes a port"
        assert "expose" not in service


def test_development_stack_publishes_on_loopback_only():
    for name, service in services(DEV_COMPOSE).items():
        for entry in as_list(service.get("ports")):
            assert parse_port(entry)["host_ip"] == "127.0.0.1", f"{name} publishes {entry} beyond this machine"


# =============================================================================
# Privileges
# =============================================================================


@pytest.mark.parametrize("path", ALL_COMPOSE_FILES, ids=rel)
def test_no_service_mounts_the_docker_socket_or_the_host_root(path):
    for name, service in services(path).items():
        for volume in volume_strings(service):
            source = volume.split(":")[0]
            assert "docker.sock" not in volume, f"{name} mounts the Docker socket"
            assert "containerd.sock" not in volume, f"{name} mounts the containerd socket"
            assert source not in ("/", "/var/run", "/run", "/proc", "/sys", "/var/lib/docker"), (
                f"{name} mounts {source} from the host"
            )


def test_server_stack_has_no_privileged_service():
    forbidden = ("privileged", "cap_add", "devices", "device_cgroup_rules", "pid", "ipc", "userns_mode", "cgroup_parent")
    for name, service in services(PROD_COMPOSE).items():
        for key in forbidden:
            assert key not in service, f"{name} sets {key}"
        assert service.get("network_mode") is None, f"{name} sets network_mode"
        for option in as_list(service.get("security_opt")):
            assert "unconfined" not in str(option), f"{name} switches a confinement off: {option}"
            assert not str(option).startswith("label:disable"), f"{name} disables labelling"


WORKER_CAPABILITIES = ["SYS_ADMIN", "NET_ADMIN", "SYS_CHROOT", "SETUID", "SETGID", "CHOWN", "FOWNER", "DAC_OVERRIDE"]
WORKER_SECURITY_OPTIONS = ["apparmor=unconfined", "writable-cgroups=true"]


def test_no_container_is_privileged_and_the_worker_has_exactly_the_validated_capabilities():
    """The worker ran its self-test and the host suite with these eight capabilities; any one less and it cannot run."""
    for path in ALL_COMPOSE_FILES:
        assert [n for n, s_ in services(path).items() if s_.get("privileged")] == [], rel(path)
    worker_services = services(WORKER_COMPOSE)
    assert list(worker_services) == ["worker"], "the worker host must run the worker and nothing else"
    for path in (WORKER_COMPOSE, DEV_COMPOSE):
        worker = services(path)["worker"]
        assert worker.get("cap_drop") == ["ALL"], rel(path)
        assert worker.get("cap_add") == WORKER_CAPABILITIES, rel(path)
        assert as_list(worker.get("security_opt")) == WORKER_SECURITY_OPTIONS, rel(path)
        assert worker.get("cgroup") == "private", "the entry point needs a private cgroup namespace"
        assert worker.get("network_mode") is None and "pid" not in worker and "devices" not in worker
        assert not any("seccomp" in str(o) or "systempaths" in str(o) for o in as_list(worker.get("security_opt"))), (
            "Docker's system-call filter and masked paths must stay on"
        )
    assert "no-new-privileges:true" not in as_list(worker_services["worker"].get("security_opt")), (
        "isolate is setuid root; no-new-privileges would stop it"
    )


def test_worker_validation_and_ci_use_the_shape_of_the_compose_file():
    script = read(ROOT / "scripts" / "deploy" / "validate-worker.sh")
    assert f'CAPABILITIES="{" ".join(WORKER_CAPABILITIES)}"' in script
    assert f'SECURITY_OPTIONS="{" ".join(WORKER_SECURITY_OPTIONS)}"' in script
    box = next(t for t in tmpfs_strings(services(WORKER_COMPOSE)["worker"]) if t.startswith("/var/local/lib/isolate"))
    assert f'BOX_TMPFS="{box}"' in script
    document = load_yaml(WORKFLOWS / "ci.yml")
    sandbox = " ; ".join(step.get("run", "") for step in document["jobs"]["sandbox"]["steps"])
    assert re.findall(r"--cap-add (\S+)", sandbox) == WORKER_CAPABILITIES
    assert re.findall(r"--security-opt (\S+)", sandbox) == WORKER_SECURITY_OPTIONS
    assert "--cap-drop ALL" in sandbox and "--privileged" not in sandbox and "--cgroupns=private" in sandbox
    assert "prepare-worker-host.sh" in sandbox, "a hosted runner has swap and piped core dumps; the entry point refuses it"


def test_development_stack_keeps_its_warning():
    text = read(DEV_COMPOSE)
    assert "must not do" in text and "for development" in text, "the development file must keep its warning"
    assert [n for n, s_ in services(DEV_COMPOSE).items() if "cap_add" in s_] == ["worker"]


def test_backend_services_drop_every_capability_and_have_a_read_only_root():
    for name in ("api", "scheduler", "internal"):
        service = services(PROD_COMPOSE)[name]
        assert service.get("read_only") is True, name
        assert service.get("cap_drop") == ["ALL"], name
        assert "no-new-privileges:true" in as_list(service.get("security_opt")), name
        assert any(t.split(":")[0] == "/tmp" for t in tmpfs_strings(service)), name


def test_services_reachable_from_outside_cannot_gain_privileges():
    for name in ("proxy", "admin-web", "api"):
        options = as_list(services(PROD_COMPOSE)[name].get("security_opt"))
        assert "no-new-privileges:true" in options, name


def test_worker_secrets_are_limited_to_its_own_token():
    """The worker host must hold nothing it could use against the server except the worker token."""
    keys = set(environment(services(WORKER_COMPOSE)["worker"]))
    assert not {k for k in keys if "DATABASE" in k or "POSTGRES" in k or "SECRET_KEY" in k or "REDIS" in k or "OIDC" in k}


# =============================================================================
# Structure: dependencies, networks, health checks, volumes, paths
# =============================================================================


@pytest.mark.parametrize("path", ALL_COMPOSE_FILES, ids=rel)
def test_every_depends_on_target_exists(path):
    defined = services(path)
    for name, service in defined.items():
        for target in depends_on(service):
            assert target in defined, f"{name} depends on {target}, which {rel(path)} does not define"


@pytest.mark.parametrize("path", ALL_COMPOSE_FILES, ids=rel)
def test_a_service_healthy_condition_needs_a_health_check(path):
    """depends_on with condition service_healthy waits for ever on a service without a health check."""
    defined = services(path)
    backend_image_has_one = any(w == "HEALTHCHECK" for w, _ in dockerfile_instructions(BACKEND_DOCKERFILE))
    for name, service in defined.items():
        value = service.get("depends_on")
        if not isinstance(value, dict):
            continue
        for target, options in value.items():
            if (options or {}).get("condition") != "service_healthy":
                continue
            target_service = defined[target]
            from_image = backend_image_has_one and "backend.Dockerfile" in str(
                (target_service.get("build") or {}).get("dockerfile", "")
            )
            has_check = bool((target_service.get("healthcheck") or {}).get("test"))
            assert has_check or from_image, f"{name} waits for {target}, which has no health check"


@pytest.mark.parametrize("path", ALL_COMPOSE_FILES, ids=rel)
def test_every_service_has_an_image_or_a_build(path):
    for name, service in services(path).items():
        assert "image" in service or "build" in service, name


@pytest.mark.parametrize("path", ALL_COMPOSE_FILES, ids=rel)
def test_networks_and_named_volumes_used_are_declared(path):
    document = load_yaml(path)
    networks = set(document.get("networks") or {})
    volumes = set(document.get("volumes") or {})
    for name, service in document["services"].items():
        for network in as_list(service.get("networks")):
            assert network in networks, f"{name} uses undeclared network {network}"
        for volume in volume_strings(service):
            source = volume.split(":")[0]
            if not source.startswith((".", "/", "~", "$")):
                assert source in volumes, f"{name} uses undeclared volume {source}"


def test_private_networks_have_no_route_out_and_hold_the_right_services():
    document = load_yaml(PROD_COMPOSE)
    networks = document["networks"]
    assert networks["app"] == {"internal": True}
    assert networks["data"] == {"internal": True}
    members: dict[str, set[str]] = {}
    for name, service in document["services"].items():
        for network in as_list(service.get("networks")):
            members.setdefault(network, set()).add(name)
        assert service.get("networks"), f"{name} would join the default network"
    assert members["edge"] == {"proxy"}, "only the proxy may be on the network that publishes ports"
    assert members["egress"] == {"api"}, "only the public API may have a route out"
    assert as_list(document["services"]["db"]["networks"]) == ["data"]
    assert as_list(document["services"]["redis"]["networks"]) == ["data"]
    assert "data" not in as_list(document["services"]["proxy"]["networks"]), "the proxy must not reach the database"
    assert as_list(document["services"]["scheduler"]["networks"]) == ["data"]
    assert set(as_list(document["services"]["internal"]["networks"])) == {"app", "data"}


def test_health_checks_are_defined_for_database_redis_and_api():
    defined = services(PROD_COMPOSE)
    assert defined["db"]["healthcheck"]["test"][0] in ("CMD", "CMD-SHELL")
    assert "pg_isready" in " ".join(defined["db"]["healthcheck"]["test"])
    assert "redis-cli" in " ".join(defined["redis"]["healthcheck"]["test"])
    assert "PONG" in " ".join(defined["redis"]["healthcheck"]["test"]), "redis-cli exits 0 for an error reply too"
    # The API's check comes from the image it is built from.
    assert "backend.Dockerfile" in defined["api"]["build"]["dockerfile"]
    healthchecks = [rest for word, rest in dockerfile_instructions(BACKEND_DOCKERFILE) if word == "HEALTHCHECK"]
    assert len(healthchecks) == 1 and "http://127.0.0.1:8000/api/v1/health" in healthchecks[0]
    assert "healthcheck" in defined["internal"], "the internal listener serves another path on another port"
    assert "http://127.0.0.1:8100/internal/health" in " ".join(defined["internal"]["healthcheck"]["test"])
    for name in ("proxy", "admin-web"):
        assert "healthcheck" in defined[name], name


def test_health_check_urls_exist_in_the_application():
    health = read(BACKEND / "app" / "api" / "v1" / "health.py")
    assert 'APIRouter(prefix="/health"' in health and '@router.get(""' in health
    assert 'prefix = "/api/v1"' in read(BACKEND / "app" / "main.py")
    assert '@app.get("/internal/health"' in read(BACKEND / "app" / "internal_main.py")
    assert '@router.get("/ready"' in health, "prometheus.yml and the validation script probe /health/ready"


@pytest.mark.parametrize("path", [PROD_COMPOSE, DEV_COMPOSE], ids=rel)
def test_health_check_programs_are_in_their_images(path):
    for name, service in services(path).items():
        check = service.get("healthcheck")
        if not check:
            continue
        test = check["test"]
        image = str(service.get("image", ""))
        family = image.split(":")[0].split("/")[-1]
        dockerfile = str((service.get("build") or {}).get("dockerfile", ""))
        if "backend.Dockerfile" in dockerfile:
            family = "backend"
        elif "admin-web.Dockerfile" in dockerfile:
            family = "nginx"
        assert family in HEALTHCHECK_PROGRAMS, f"{name}: no list of programs for image {image or dockerfile}"
        if test[0] == "CMD":
            programs = [test[1]]
        else:
            assert test[0] == "CMD-SHELL", test
            programs = [part.split()[0] for part in test[1].split("|")]
        for program in programs:
            assert program in HEALTHCHECK_PROGRAMS[family], f"{name}: {program} is not known to be in {family}"
        if family == "nginx":
            # For a service built here, the image that matters is the last FROM of its Dockerfile.
            reference = image
            if "admin-web.Dockerfile" in dockerfile:
                reference = next(
                    rest.split()[0] for word, rest in reversed(dockerfile_instructions(ADMIN_DOCKERFILE)) if word == "FROM"
                )
            assert reference.endswith("-alpine"), f"{name}: curl is in nginx's -alpine image, not in {reference}"


def test_backend_waits_for_a_healthy_database_and_redis():
    for name in ("api", "scheduler", "internal"):
        value = services(PROD_COMPOSE)[name]["depends_on"]
        assert value["db"]["condition"] == "service_healthy", name
        assert value["redis"]["condition"] == "service_healthy", name


def test_long_running_production_services_restart_on_their_own():
    for path in PRODUCTION_COMPOSE_FILES:
        for name, service in services(path).items():
            assert service.get("restart") == "unless-stopped", f"{rel(path)}: {name}"


def test_database_volume_is_mounted_where_this_postgresql_keeps_its_data():
    for path in (PROD_COMPOSE, DEV_COMPOSE):
        db = services(path)["db"]
        major = int(re.match(r"postgres:(\d+)", db["image"]).group(1))
        mounts = {v.split(":")[0]: v.split(":")[1] for v in volume_strings(db)}
        # Images for PostgreSQL 18 and later declare /var/lib/postgresql as the
        # volume and keep data in /var/lib/postgresql/<major>/docker.
        expected = "/var/lib/postgresql" if major >= 18 else "/var/lib/postgresql/data"
        assert mounts == {"db-data": expected}, f"{rel(path)}: data would land in an anonymous volume"


def test_redis_is_not_durable_on_purpose():
    command = services(PROD_COMPOSE)["redis"]["command"]
    assert command[command.index("--save") + 1] == "" and command[command.index("--appendonly") + 1] == "no"


@pytest.mark.parametrize("path", ALL_COMPOSE_FILES, ids=rel)
def test_paths_in_compose_files_exist(path):
    base = path.parent
    for name, service in services(path).items():
        build = service.get("build")
        if build:
            context = (base / build["context"]).resolve()
            assert context == ROOT, f"{name}: the Dockerfiles expect the repository root as context"
            assert (context / build["dockerfile"]).is_file(), f"{name}: {build['dockerfile']} not found"
        for volume in volume_strings(service):
            source = volume.split(":")[0]
            if source.startswith("."):
                assert (base / source).exists(), f"{name}: bind mount source {source} does not exist"


def test_proxy_mounts_its_configuration_and_certificates_read_only():
    volumes = volume_strings(services(PROD_COMPOSE)["proxy"])
    assert "../nginx/nginx.conf:/etc/nginx/nginx.conf:ro" in volumes
    assert "../nginx/certs:/etc/nginx/certs:ro" in volumes


def test_prometheus_targets_are_services_on_the_ports_they_listen_on():
    document = load_yaml(PROMETHEUS)
    defined = services(PROD_COMPOSE)
    targets = [t for job in document["scrape_configs"] for static in job["static_configs"] for t in static["targets"]]
    assert "http://api:8000/api/v1/health/ready" in targets
    assert "http://internal:8100/internal/health" in targets
    for target in targets:
        host = re.sub(r"^https?://", "", target).split("/")[0].split(":")[0]
        assert host in defined, f"prometheus.yml probes {host}, which is not a service"
    relabel = [r for job in document["scrape_configs"] for r in job.get("relabel_configs", [])]
    assert any(r.get("replacement") == "blackbox:9115" for r in relabel) and "blackbox" in defined


# =============================================================================
# Production settings
# =============================================================================


def test_production_stack_sets_the_flags_production_requires():
    defined = services(PROD_COMPOSE)
    for name in ("api", "scheduler", "internal"):
        env = environment(defined[name])
        assert env["SECUREC_ENV"] == "production", name
        assert env["SECUREC_DEMO_MODE"] == "0", name
        assert env["SECUREC_SERVE_INTERNAL_API"] == "0", name
        assert env["SECUREC_AUTO_CREATE_SCHEMA"] == "0", name
        assert env["SECUREC_DOCS_ENABLED"] == "0", name
        assert env["SECUREC_DATABASE_URL"].startswith("postgresql+psycopg://"), name
        assert env["SECUREC_REDIS_URL"].startswith("redis://redis:"), name
        assert env["SECUREC_PUBLIC_BASE_URL"].startswith("https://"), name
    schedulers = [n for n in ("api", "scheduler", "internal") if environment(defined[n])["SECUREC_RUN_SCHEDULER"] == "1"]
    assert schedulers == ["scheduler"], "exactly one process may run the scheduler"
    assert environment(services(WORKER_COMPOSE)["worker"])["SECUREC_ENV"] == "production"
    assert environment(services(WORKER_COMPOSE)["worker"])["SECUREC_SANDBOX"] == "isolate"


def test_backend_accepts_the_production_environment_of_the_compose_file():
    """Feed the Compose environment (with sample secrets) to the backend's own production check."""
    sys.path.insert(0, str(BACKEND))
    try:
        from app.core.config import Settings
    except Exception as exc:  # pragma: no cover - depends on the environment
        pytest.skip(f"the backend settings module could not be imported here: {exc}")
    finally:
        sys.path.remove(str(BACKEND))
    for name in ("api", "scheduler", "internal"):
        values = {
            key[len("SECUREC_") :].lower(): substitute(value, SAMPLE_VALUES)
            for key, value in environment(services(PROD_COMPOSE)[name]).items()
            if key.startswith("SECUREC_")
        }
        unknown = set(values) - set(Settings.model_fields)
        assert not unknown, f"{name}: the Compose file sets variables the backend does not read: {sorted(unknown)}"
        values = {k: (v if v != "" else None) for k, v in values.items() if v != "" or k.startswith("oidc_")}
        settings = Settings(_env_file=None, **values)
        assert settings.is_production and settings.production_problems() == [], name
        assert settings.trusted_proxy_count == 1


def test_backend_refuses_the_development_environment_in_production():
    """The same check must reject the development stack's settings, or it proves nothing."""
    sys.path.insert(0, str(BACKEND))
    try:
        from app.core.config import Settings
    except Exception as exc:  # pragma: no cover - depends on the environment
        pytest.skip(f"the backend settings module could not be imported here: {exc}")
    finally:
        sys.path.remove(str(BACKEND))
    values = {
        key[len("SECUREC_") :].lower(): substitute(value, SAMPLE_VALUES)
        for key, value in environment(services(DEV_COMPOSE)["backend"]).items()
        if key.startswith("SECUREC_")
    }
    values["env"] = "production"
    problems = Settings(_env_file=None, **values).production_problems()
    text = " ".join(problems)
    assert "SECUREC_DEMO_MODE" in text and "https" in text and "SECUREC_SERVE_INTERNAL_API" in text


def test_worker_accepts_the_production_environment_of_the_worker_compose_file():
    sys.path.insert(0, str(WORKER))
    try:
        from worker.config import WorkerConfig
    finally:
        sys.path.remove(str(WORKER))
    env = {k: substitute(v, SAMPLE_VALUES) for k, v in environment(services(WORKER_COMPOSE)["worker"]).items()}
    saved = {k: os.environ.get(k) for k in env}
    try:
        os.environ.update(env)
        config = WorkerConfig.from_env()
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    assert config.env == "production" and config.sandbox == "isolate"
    assert config.ca_bundle == "", "an empty SECUREC_INTERNAL_CA_BUNDLE must mean the system trust store"
    assert config.problems() == []


# =============================================================================
# Secrets and .env.example
# =============================================================================

_SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|PRIVATE|_KEY$")


@pytest.mark.parametrize("path", ALL_COMPOSE_FILES, ids=rel)
def test_secrets_come_from_the_environment_never_from_the_file(path):
    for name, service in services(path).items():
        for key, value in environment(service).items():
            if _SECRET_NAME.search(key):
                match = re.fullmatch(r"\$\{([A-Za-z0-9_]+)(?:(:?[-?])([^}]*))?\}", value)
                assert match, f"{name}: {key} must be a single ${{VARIABLE}} reference, not {value!r}"
                if match.group(2) in (":-", "-"):
                    assert match.group(3) == "", f"{name}: {key} must not have a default value in the file"
            elif re.search(r"://[^/@\s]*:[^/@\s]*@", value):
                password = re.search(r"://[^/@\s:]*:([^/@\s]*)@", value).group(1)
                assert re.fullmatch(r"\$\{[A-Za-z0-9_]+\}", password), f"{name}: {key} embeds a literal password"


def test_required_variables_stop_compose_when_missing():
    used = variables_in(PROD_COMPOSE)
    for name in ("POSTGRES_PASSWORD", "SECUREC_SECRET_KEY", "SECUREC_WORKER_TOKEN", "SECUREC_PUBLIC_HOST",
                 "SECUREC_INSTITUTION_NAME"):
        assert any(op == ":?" for op, _ in used[name]), f"{name} is used without ':?' in the production file"
    used_by_worker = variables_in(WORKER_COMPOSE)
    for name in ("SECUREC_INTERNAL_API_URL", "SECUREC_WORKER_TOKEN"):
        assert any(op == ":?" for op, _ in used_by_worker[name]), name


def env_example() -> dict[str, tuple[str, bool]]:
    """Variables in .env.example: name -> (value, whether the line is commented out)."""
    found: dict[str, tuple[str, bool]] = {}
    for line in read(ENV_EXAMPLE).splitlines():
        match = re.match(r"^(#?)([A-Z][A-Z0-9_]*)=(.*)$", line)
        if match:
            found[match.group(2)] = (match.group(3), bool(match.group(1)))
    return found


@pytest.mark.parametrize("path", ALL_COMPOSE_FILES, ids=rel)
def test_every_variable_a_compose_file_uses_is_documented_in_env_example(path):
    documented = env_example()
    missing = sorted(set(variables_in(path)) - set(documented))
    assert not missing, f"{rel(path)} uses variables that .env.example does not mention: {missing}"


def test_every_variable_in_env_example_reaches_a_container():
    """A value in .env does nothing unless a Compose file passes it on to a service."""
    used: set[str] = set()
    for path in ALL_COMPOSE_FILES:
        used |= set(variables_in(path))
    unused = sorted(set(env_example()) - used)
    assert not unused, f".env.example documents variables that no Compose file passes on: {unused}"


def test_defaults_in_the_compose_file_are_the_backends_own_defaults():
    sys.path.insert(0, str(BACKEND))
    try:
        from app.core.config import Settings
    except Exception as exc:  # pragma: no cover - depends on the environment
        pytest.skip(f"the backend settings module could not be imported here: {exc}")
    finally:
        sys.path.remove(str(BACKEND))
    checked = 0
    for key, value in environment(services(PROD_COMPOSE)["api"]).items():
        match = re.fullmatch(r"\$\{([A-Z0-9_]+):-(.+)\}", value)
        if not match or not key.startswith("SECUREC_"):
            continue
        assert match.group(1) == key, f"{key} is filled from another variable, {match.group(1)}"
        default = Settings.model_fields[key[len("SECUREC_") :].lower()].default
        assert str(default) == match.group(2), f"{key}: the Compose default {match.group(2)} is not the backend's {default}"
        checked += 1
    assert checked >= 11
    documented = env_example()
    for name in ("SECUREC_DB_CONNECT_TIMEOUT_SECONDS", "SECUREC_DB_LOCK_TIMEOUT_SECONDS",
                 "SECUREC_DB_IDLE_IN_TRANSACTION_TIMEOUT_SECONDS", "SECUREC_DB_POOL_SIZE", "SECUREC_DB_MAX_OVERFLOW"):
        value, commented = documented[name]
        assert commented, f"{name} is optional and must be commented out in .env.example"
        assert value == str(Settings.model_fields[name[len("SECUREC_") :].lower()].default), name


def test_env_example_contains_no_secret_values():
    for name, (value, _commented) in env_example().items():
        if _SECRET_NAME.search(name):
            assert value == "", f".env.example must leave {name} empty"


def test_env_example_keeps_the_worker_listener_on_loopback_until_configured():
    assert env_example()["SECUREC_INTERNAL_BIND"] == ("127.0.0.1", False)
    assert env_example()["SECUREC_INTERNAL_API_URL"][0].startswith("https://")


def test_env_files_are_ignored_by_git_and_by_image_builds():
    gitignore = read(ROOT / ".gitignore").splitlines()
    assert ".env" in gitignore and ".env.*" in gitignore and "!.env.example" in gitignore
    for path in (".env", ".env.production", ".env.securec-validate", "apps/admin-web/.env", "apps/admin-web/.env.local"):
        assert docker_ignored(path), f".dockerignore lets {path} into the build context"
    assert not docker_ignored(".env.example")


# =============================================================================
# nginx
# =============================================================================


@pytest.mark.parametrize("path", [NGINX_CONF, ADMIN_STATIC_CONF, ADMIN_DEV_CONF], ids=rel)
def test_nginx_files_parse_and_use_each_directive_where_nginx_allows_it(path):
    top = "main" if path == NGINX_CONF else "http"  # the other two are included inside http {}
    for directive, context in walk(parse_nginx(path), top):
        assert directive.name in NGINX_CONTEXTS, (
            f"{rel(path)}:{directive.line}: '{directive.name}' is not in the table of checked directives"
        )
        assert context in NGINX_CONTEXTS[directive.name], (
            f"{rel(path)}:{directive.line}: '{directive.name}' is not allowed in '{context}'"
        )


def test_websocket_location_forwards_the_upgrade():
    public = server_on(443)
    location = locations(public)["/api/v1/ws/"]
    headers = {d.args[0]: d.args[1] for d in location.children("proxy_set_header")}
    assert location.children("proxy_http_version")[0].args == ["1.1"]
    assert headers["Upgrade"] == "$http_upgrade"
    assert headers["Connection"] == "$connection_upgrade"
    assert proxied_upstream(location) == "api"
    maps = [d for d in nginx_http().children("map") if d.args == ["$http_upgrade", "$connection_upgrade"]]
    assert len(maps) == 1
    entries = {d.name: d.args for d in maps[0].block}
    assert entries["default"] == ["upgrade"] and entries[""] == ["close"]
    # An examination lasts hours and the application pings every 30 s at most.
    assert nginx_seconds(location.children("proxy_read_timeout")[0].args[0]) >= 300
    assert nginx_seconds(location.children("proxy_send_timeout")[0].args[0]) >= 300


def test_websocket_location_covers_every_websocket_route_of_the_application():
    routes = re.findall(r'@router\.websocket\("([^"]+)"\)', read(BACKEND / "app" / "api" / "v1" / "ws.py"))
    assert routes, "no WebSocket routes were found in the application"
    for route in routes:
        assert ("/api/v1" + route).startswith("/api/v1/ws/"), f"{route} would miss the WebSocket location"


def test_tls_listeners_allow_tls_1_2_and_1_3_only():
    http = nginx_http()
    tls_servers = [s for s in nginx_servers() if "ssl" in s.children("listen")[0].args]
    assert {listen_port(s) for s in tls_servers} == {443, 8443}
    for server in tls_servers:
        protocols = (server.children("ssl_protocols") or http.children("ssl_protocols"))[0].args
        assert set(protocols) <= {"TLSv1.2", "TLSv1.3"}, f"port {listen_port(server)} allows {protocols}"
        assert "TLSv1.3" in protocols and "TLSv1.2" in protocols
        assert server.children("ssl_certificate") and server.children("ssl_certificate_key")
    plain = [s for s in nginx_servers() if "ssl" not in s.children("listen")[0].args]
    assert [listen_port(s) for s in plain] == [80]


def test_tls_1_2_cipher_suites_have_forward_secrecy_and_authenticated_encryption():
    http = nginx_http()
    for server in (server_on(443), server_on(8443)):
        ciphers = (server.children("ssl_ciphers") or http.children("ssl_ciphers"))
        assert ciphers, f"port {listen_port(server)} uses nginx's default cipher list"
        for suite in ciphers[0].args[0].split(":"):
            assert suite.startswith(("ECDHE-", "DHE-")), f"{suite} has no forward secrecy"
            assert "GCM" in suite or "CHACHA20-POLY1305" in suite, f"{suite} is not an AEAD suite"
            assert not re.search(r"RC4|3DES|MD5|NULL|EXPORT|anon|-SHA$", suite), suite


def test_port_80_only_redirects_to_https():
    server = server_on(80)
    assert [d.name for d in server.block] == ["listen", "server_name", "return"]
    assert server.children("return")[0].args == ["301", "https://$host$request_uri"]


def test_hsts_is_sent_once_by_the_public_listener():
    public = server_on(443)
    hsts = [d for d in public.children("add_header") if d.args[0] == "Strict-Transport-Security"]
    assert len(hsts) == 1 and hsts[0].args[-1] == "always"
    assert re.search(r"max-age=(\d+)", hsts[0].args[1]) and int(re.search(r"max-age=(\d+)", hsts[0].args[1]).group(1)) >= 15552000
    # add_header is inherited only by blocks that set no add_header of their own.
    for path, location in locations(public).items():
        assert not location.children("add_header"), f"location {path} would drop the server's headers"
        assert not location.children("proxy_hide_header"), f"location {path} would drop the server's proxy_hide_header"


def test_headers_set_by_both_proxy_and_application_are_not_sent_twice():
    middleware = read(BACKEND / "app" / "core" / "middleware.py")
    set_by_api = set(re.findall(r'headers\.append\(\(b"([a-z-]+)"', middleware))
    set_by_portal = {d.args[0].lower() for d, _ in walk(parse_nginx(ADMIN_STATIC_CONF), "http") if d.name == "add_header"}
    public = server_on(443)
    hidden = {d.args[0].lower() for d in public.children("proxy_hide_header")}
    for header in public.children("add_header"):
        name = header.args[0].lower()
        if name in set_by_api | set_by_portal:
            assert name in hidden, f"{header.args[0]} is added by the proxy and by an upstream, and not hidden"


def test_forwarded_headers_match_the_backends_trusted_proxy_setting():
    """One proxy, which REPLACES X-Forwarded-For; the backend trusts exactly one entry."""
    assert environment(services(PROD_COMPOSE)["api"])["SECUREC_TRUSTED_PROXY_COUNT"] == "1"
    deps = read(BACKEND / "app" / "security" / "deps.py")
    assert "forwarded[-settings.trusted_proxy_count]" in deps, "the backend's reading of X-Forwarded-For changed"
    public = server_on(443)
    to_api = [loc for loc in locations(public).values() if proxied_upstream(loc) == "api"]
    assert len(to_api) == 3
    for location in to_api:
        headers = {d.args[0]: d.args[1] for d in location.children("proxy_set_header")}
        assert headers["X-Forwarded-For"] == "$remote_addr", (
            f"location {location.args[-1]} must set, not append to, X-Forwarded-For"
        )
        assert headers["X-Forwarded-Proto"] == "https"
        assert headers["Host"] == "$host"
    assert "$proxy_add_x_forwarded_for" not in read(NGINX_CONF)
    assert "$http_x_forwarded_for" not in read(NGINX_CONF)
    command = next(rest for word, rest in dockerfile_instructions(BACKEND_DOCKERFILE) if word == "CMD")
    assert "--proxy-headers" in json.loads(command)


def test_public_listener_never_reaches_the_worker_listener():
    public = server_on(443)
    public_locations = locations(public)
    assert public_locations["/internal/"].children("return")[0].args == ["404"]
    assert not public_locations["/internal/"].children("proxy_pass")
    for path, location in public_locations.items():
        assert proxied_upstream(location) != "internal", f"public location {path} is routed to the worker API"
    assert {path: proxied_upstream(loc) for path, loc in public_locations.items()} == {
        "/internal/": None,
        "/api/v1/ws/": "api",
        "/api/v1/auth/": "api",
        "/api/": "api",
        "/": "portal",
    }


def test_worker_listener_serves_the_worker_api_and_nothing_else():
    private = server_on(8443)
    private_locations = locations(private)
    assert {path: proxied_upstream(loc) for path, loc in private_locations.items()} == {"/internal/": "internal", "/": None}
    assert private_locations["/"].children("return")[0].args == ["404"]
    # The internal application accepts 8 MiB bodies (app/internal_main.py).
    assert nginx_bytes(private.children("client_max_body_size")[0].args[0]) == 8 * 1024 * 1024
    assert "8 * 1024 * 1024" in read(BACKEND / "app" / "internal_main.py")


def test_application_routes_match_what_the_proxy_forwards():
    assert 'prefix="/internal/v1/worker"' in read(BACKEND / "app" / "api" / "internal.py")
    assert 'prefix="/auth"' in read(BACKEND / "app" / "api" / "v1" / "auth.py")
    env = environment(services(PROD_COMPOSE)["api"])
    assert env["SECUREC_SERVE_INTERNAL_API"] == "0", "the public application must not serve the worker API at all"


def test_every_upstream_is_a_compose_service_listening_on_that_port():
    defined = services(PROD_COMPOSE)
    proxy_networks = set(as_list(defined["proxy"]["networks"]))
    upstreams = {u.args[0]: u for u in nginx_http().children("upstream")}
    listening = {
        "api": re.search(r'"--port", "(\d+)"', next(r for w, r in dockerfile_instructions(BACKEND_DOCKERFILE) if w == "CMD")).group(1),
        "internal": defined["internal"]["command"][defined["internal"]["command"].index("--port") + 1],
        "admin-web": parse_nginx(ADMIN_STATIC_CONF)[0].children("listen")[0].args[0],
    }
    seen = set()
    for name, upstream in upstreams.items():
        for server in upstream.children("server"):
            host, port = server.args[0].split(":")
            seen.add(host)
            assert host in defined, f"upstream {name} points at {host}, which is not a service"
            assert proxy_networks & set(as_list(defined[host]["networks"])), f"the proxy shares no network with {host}"
            assert port == listening[host], f"upstream {name} uses port {port}; {host} listens on {listening[host]}"
            assert host in depends_on(defined["proxy"]), f"the proxy does not depend on {host}"
    assert seen == {"api", "internal", "admin-web"}
    for server in nginx_servers():
        for location in server.children("location"):
            target = proxied_upstream(location)
            assert target is None or target in upstreams, f"proxy_pass to undeclared upstream {target}"


def test_upstream_names_are_resolved_again_at_run_time():
    http = nginx_http()
    resolver = http.children("resolver")
    assert resolver and resolver[0].args[0] == "127.0.0.11", "Docker's embedded DNS server"
    assert any(a.startswith("valid=") for a in resolver[0].args), "Docker's own TTL is ten minutes"
    limit_zones = {re.search(r"zone=([^:]+)", " ".join(d.args)).group(1)
                   for d in http.children("limit_req_zone") + http.children("limit_conn_zone")}
    zones = set()
    for upstream in http.children("upstream"):
        assert all("resolve" in s.args for s in upstream.children("server")), upstream
        zone = upstream.children("zone")
        assert zone, f"upstream {upstream.args[0]}: 'resolve' needs a shared-memory zone"
        zones.add(zone[0].args[0])
    assert len(zones) == 3
    assert not zones & limit_zones, "a shared-memory zone name is used for two different things"
    tag = re.match(r"nginx:(\d+)\.(\d+)", services(PROD_COMPOSE)["proxy"]["image"])
    assert (int(tag.group(1)), int(tag.group(2))) >= (1, 28), "'resolve' needs nginx 1.27.3 or later"


def test_a_vanished_upstream_address_is_given_up_quickly():
    """Found in the first real run: with the default of 60 s a request hung when a replica was removed."""
    timeouts = nginx_http().children("proxy_connect_timeout")
    assert timeouts, "nginx's default upstream connect time-out is 60 s"
    assert nginx_seconds(timeouts[0].args[0]) <= 5


def test_no_process_writes_query_strings_to_its_log():
    """Found in the first real run: uvicorn's own access log printed the query string of every request."""
    command = json.loads(next(rest for word, rest in dockerfile_instructions(BACKEND_DOCKERFILE) if word == "CMD"))
    assert "--no-access-log" in command, "uvicorn's access log includes query strings (one-time sign-in codes)"
    assert "--no-access-log" in services(PROD_COMPOSE)["internal"]["command"]
    for name in ("api", "scheduler"):
        assert "command" not in services(PROD_COMPOSE)[name], f"{name} must use the image's command"
    middleware = read(BACKEND / "app" / "core" / "middleware.py")
    assert '"path": path' in middleware and "query_string" not in middleware, "the application's own access line changed"


def test_proxy_listens_on_exactly_the_ports_compose_publishes():
    listening = {listen_port(s) for s in nginx_servers()}
    published = {int(parse_port(e)["target"]) for e in services(PROD_COMPOSE)["proxy"]["ports"]}
    assert listening == published == {80, 443, 8443}


def test_certificate_files_are_the_four_the_readme_names():
    paths = sorted(d.args[0] for s in nginx_servers() for d in s.children("ssl_certificate") + s.children("ssl_certificate_key"))
    assert paths == [
        "/etc/nginx/certs/fullchain.pem",
        "/etc/nginx/certs/internal-fullchain.pem",
        "/etc/nginx/certs/internal-privkey.pem",
        "/etc/nginx/certs/privkey.pem",
    ]
    readme = read(INFRA / "nginx" / "certs" / "README.md")
    for path in paths:
        assert Path(path).name in readme


def test_rate_limit_zones_used_are_declared_and_answer_429():
    http = nginx_http()
    declared = {re.search(r"zone=([^:]+)", " ".join(d.args)).group(1)
                for d in http.children("limit_req_zone") + http.children("limit_conn_zone")}
    for directive, _context in walk(parse_nginx(NGINX_CONF), "main"):
        if directive.name == "limit_req":
            assert re.search(r"zone=(\S+)", " ".join(directive.args)).group(1) in declared
        if directive.name == "limit_conn":
            assert directive.args[0] in declared
    assert http.children("limit_req_status")[0].args == ["429"]
    assert http.children("limit_conn_status")[0].args == ["429"]


def test_proxy_body_limit_admits_the_largest_upload_the_backend_accepts():
    config = read(BACKEND / "app" / "core" / "config.py")
    upload = int(re.search(r"max_upload_bytes: int = ([\d_]+)", config).group(1).replace("_", ""))
    limit = nginx_bytes(nginx_http().children("client_max_body_size")[0].args[0])
    assert limit >= upload + 65536, "the proxy would refuse a roster the backend accepts"


def test_access_log_omits_query_strings():
    """Sign-in redirects carry one-time codes in the query string."""
    log_format = nginx_http().children("log_format")[0]
    text = " ".join(log_format.args)
    assert "$uri" in text and "$request_uri" not in text and "$args" not in text
    assert not re.search(r"\$request(?!_method|_time)", text), "$request includes the query string"


def test_portal_container_serves_static_files_on_8080_and_proxies_nothing():
    server = parse_nginx(ADMIN_STATIC_CONF)[0]
    assert server.children("listen")[0].args == ["8080"]
    assert all(d.name != "proxy_pass" for d, _ in walk([server], "http"))
    policy = next(d.args[1] for d in server.children("add_header") if d.args[0] == "Content-Security-Policy")
    assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy and "'unsafe-eval'" not in policy


def test_development_proxy_file_is_used_only_by_the_development_stack():
    assert "admin-dev.conf" in " ".join(volume_strings(services(DEV_COMPOSE)["admin-web"]))
    assert "admin-dev.conf" not in read(PROD_COMPOSE) and "admin-dev.conf" not in read(ADMIN_DOCKERFILE).split("FROM")[-1]
    location = locations(parse_nginx(ADMIN_DEV_CONF)[1])["/api/"]
    headers = {d.args[0]: d.args[1] for d in location.children("proxy_set_header")}
    assert headers["Upgrade"] == "$http_upgrade" and headers["Connection"] == "$connection_upgrade"
    assert proxied_upstream(location) == "backend:8000" and "backend" in services(DEV_COMPOSE)


# =============================================================================
# Shell scripts and line endings
# =============================================================================

SHELL_SCRIPTS = sorted(INFRA.rglob("*.sh")) + sorted((ROOT / "scripts" / "deploy").glob("*.sh"))
LINUX_TEXT_FILES = sorted(
    p for p in list(INFRA.rglob("*")) + [DEV_COMPOSE, DOCKERIGNORE, ENV_EXAMPLE] + list(WORKFLOWS.glob("*.yml"))
    + list((ROOT / "scripts" / "deploy").glob("*"))
    if p.is_file() and p.suffix in ("", ".sh", ".py", ".yml", ".conf", ".Dockerfile", ".example", ".dockerignore", ".md")
)


def test_the_expected_shell_scripts_were_found():
    assert {rel(p) for p in SHELL_SCRIPTS} == {
        "infrastructure/backup/backup.sh",
        "infrastructure/backup/restore.sh",
        "infrastructure/docker/worker-entrypoint.sh",
        "scripts/deploy/install-docker.sh",
        "scripts/deploy/prepare-worker-host.sh",
        "scripts/deploy/probe-from-outside.sh",
        "scripts/deploy/validate-deployment.sh",
        "scripts/deploy/validate-worker.sh",
    }


@pytest.mark.parametrize("path", SHELL_SCRIPTS, ids=rel)
def test_shell_scripts_have_a_shebang_and_lf_line_endings(path):
    data = path.read_bytes()
    assert data.startswith(b"#!/bin/sh\n") or data.startswith(b"#!/usr/bin/env bash\n"), "missing or unusual shebang"
    assert b"\r" not in data, "CR characters: the script would fail on Linux"
    assert data.endswith(b"\n")


@pytest.mark.parametrize("path", LINUX_TEXT_FILES, ids=rel)
def test_files_read_on_linux_have_lf_line_endings(path):
    assert b"\r" not in path.read_bytes(), f"{rel(path)} has CR characters"


@pytest.mark.parametrize("path", SHELL_SCRIPTS, ids=rel)
def test_shell_scripts_pass_a_syntax_check(path):
    """`sh -n` / `bash -n`: syntax only, nothing is executed."""
    shebang = path.read_bytes().split(b"\n", 1)[0].decode()
    wanted = "bash" if "bash" in shebang else "sh"
    shell = shutil.which(wanted) or shutil.which("bash")
    if shell is None:
        pytest.skip(f"no {wanted} on PATH on this machine; the syntax check was not run")
    completed = subprocess.run([shell, "-n", str(path)], capture_output=True, text=True, timeout=60, check=False)
    assert completed.returncode == 0, completed.stderr


def test_python_helpers_of_the_validation_parse():
    for path in sorted((ROOT / "scripts" / "deploy").glob("*.py")):
        ast.parse(read(path), filename=str(path), feature_version=(3, 10))


def test_gitattributes_forces_lf_on_checkout():
    assert "* text=auto eol=lf" in read(ROOT / ".gitattributes")


# =============================================================================
# Backup and restore
# =============================================================================


def shell_code(path: Path) -> str:
    """The script without comment lines, continued lines joined."""
    lines = [line for line in read(path).splitlines() if not line.lstrip().startswith("#")]
    return re.sub(r"\\\n\s*", " ", "\n".join(lines))


def test_backup_runs_the_reviewed_pg_dump_and_verifies_the_whole_archive():
    code = shell_code(BACKUP_SH)
    assert "compose exec -T db pg_dump --username securec --dbname securec --format custom --no-owner" in code
    assert "compose exec -T db pg_restore --file=/dev/null" in code, "the dump must be read back to its end"
    assert code.index("pg_restore --file=/dev/null") < code.index('mv "${PARTIAL}" "${FILE}"')
    assert code.index('mv "${PARTIAL}" "${FILE}"') < code.index("-delete"), "old backups go only after a good new one"
    assert "umask 077" in code and "set -eu" in code
    assert 'sha256sum "${NAME}"' in code, "the checksum file must name the dump without a directory"
    assert "trap cleanup EXIT" in code


def test_restore_never_reads_a_failed_check_as_no_examination_running():
    code = shell_code(RESTORE_SH)
    assert "|| echo 0" not in code, "a query that fails must not count as zero running examinations"
    assert "UNABLE_TO_VERIFY" in code
    assert "to_regclass('public.examinations')" in code
    assert "status IN ('ACTIVE','PAUSED')" in code
    enums = read(BACKEND / "app" / "enums.py")
    assert 'ACTIVE = "ACTIVE"' in enums and 'PAUSED = "PAUSED"' in enums
    assert '__tablename__ = "examinations"' in read(BACKEND / "app" / "models" / "exam.py")


def test_restore_leaves_the_live_database_alone_until_the_dump_is_restored():
    code = shell_code(RESTORE_SH)
    assert "--clean" not in code, "dropping objects in the live database cannot be undone when the restore fails"
    restore = 'compose exec -T db pg_restore --username securec --dbname "${SCRATCH_DB}" --no-owner --exit-on-error'
    assert restore in code
    assert 'SCRATCH_DB="securec_restore"' in code
    assert "CREATE DATABASE ${SCRATCH_DB} TEMPLATE template0" in code
    swap = code.index("ALTER DATABASE securec RENAME TO ${REPLACED_DB}")
    assert code.index(restore) < code.index("SELECT version_num FROM alembic_version") < swap
    assert "--single-transaction" in code[code.rindex("db_psql", 0, swap):swap], "both renames or neither"
    assert "DROP DATABASE ${REPLACED_DB}" in code and "DROP DATABASE IF EXISTS securec" not in code.replace(
        "DROP DATABASE IF EXISTS ${SCRATCH_DB}", ""
    ), "the script may drop its own scratch database only"


def test_restore_asks_first_and_cannot_have_its_answer_swallowed():
    code = shell_code(RESTORE_SH)
    confirm = code.index('[ "${ANSWER}" = "RESTORE" ]')
    assert confirm < code.index("compose stop api scheduler internal")
    assert "[ -t 0 ]" in code and 'RESTORE_CONFIRM:-}" = "RESTORE"' in code
    for line in code.splitlines():
        if "compose exec -T" in line and "pg_restore --username" not in line:
            assert "< /dev/null" in line, f"this command would read the script's standard input: {line.strip()}"


def test_restore_migrates_before_starting_and_holds_the_scheduler_back():
    code = shell_code(RESTORE_SH)
    migrate = code.index("compose run --rm --no-deps -T api python -m app.cli migrate")
    start = code.index("compose up -d --no-deps api internal")
    scheduler = code.index("compose up -d --no-deps scheduler")
    assert code.index("PHASE=swapped") < migrate < start < scheduler
    assert "status = 'ACTIVE'" in code and "THE SCHEDULER WAS NOT STARTED" in code
    assert "compose start api scheduler internal" not in code, "the scheduler must not be started unconditionally"


@pytest.mark.parametrize("path", [BACKUP_SH, RESTORE_SH], ids=rel)
def test_backup_scripts_can_be_pointed_at_another_compose_project(path):
    code = shell_code(path)
    assert 'docker compose -p "${SECUREC_COMPOSE_PROJECT}" --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" "$@"' in code
    assert 'ENV_FILE="${SECUREC_ENV_FILE:-.env}"' in code
    assert "docker-compose.prod.yml" in code and "docker-compose.worker.yml" not in code


def test_cli_commands_used_by_deployment_files_exist():
    cli = read(BACKEND / "app" / "cli.py")
    for command in ("migrate", "check-config", "create-admin"):
        assert f'add_parser("{command}"' in cli, command
    assert re.search(r'^app = create_app\(\)', read(BACKEND / "app" / "main.py"), re.M)
    assert re.search(r'^app = create_internal_app\(\)', read(BACKEND / "app" / "internal_main.py"), re.M)
    assert "app.internal_main:app" in services(PROD_COMPOSE)["internal"]["command"]


# =============================================================================
# The validation script
# =============================================================================


def test_validation_script_never_starts_the_execution_worker():
    code = shell_code(VALIDATE_SH)
    for line in code.splitlines():
        if "WORKER_COMPOSE" in line or "docker-compose.worker.yml" in line:
            assert not re.search(r"\b(up|run|start|restart|create|exec)\b", line.split("WORKER_COMPOSE")[-1]), (
                f"the worker Compose file is used for more than validation: {line.strip()}"
            )
    assert not re.search(r"docker\s+run[^\n]*(selftest|securec/worker)", code), "the worker image must not be run"
    assert "--privileged" not in code


def test_validation_script_uses_a_dedicated_project_and_gates_destructive_steps():
    code = shell_code(VALIDATE_SH)
    assert 'PROJECT="securec-validate"' in code
    assert "^securec-validate[a-z0-9_-]*$" in code, "the project name must be restricted to the validation prefix"
    assert "--allow-destructive" in code and "ALLOW_DESTRUCTIVE" in code
    for function in ("step_persistence", "step_restart", "step_scale", "step_backup", "step_teardown"):
        body = re.search(rf"^{function}\(\) \{{\n(.*?)^\}}", read(VALIDATE_SH), re.S | re.M)
        assert body, f"{function} not found"
        assert "require_destructive" in body.group(1).split("\n", 4)[0:4].__str__(), (
            f"{function} must check the destructive flag before doing anything"
        )
    assert 'label=com.docker.compose.project=securec-exam' in code, "it must refuse a host that runs production"
    header = read(VALIDATE_SH).split("set -", 1)[0]
    assert "has not been run" in header or "never been run" in header


def test_validation_script_does_not_print_secrets():
    code = shell_code(VALIDATE_SH)
    config_commands = [line for line in code.splitlines() if re.search(r"\bcompose\b[^|]*\sconfig(\s|$)", line)]
    assert len(config_commands) >= 5, "the Compose configuration step was not found"
    for line in config_commands:
        # "docker compose config" prints the resolved file, secrets included.
        assert re.search(r"\sconfig\s+--(quiet|services)\b", line), f"this would print resolved secrets: {line.strip()}"
    assert "--insecure" not in code and not re.search(r"curl[^\n]*\s-k\s", code), "certificates must be verified"
    for helper in ("say()", "record()"):
        body = read(VALIDATE_SH).split(helper, 1)[1].split("\n}\n", 1)[0]
        assert "redact" in body, f"{helper} writes to the evidence file without masking secrets"


# =============================================================================
# Dockerfiles and .dockerignore
# =============================================================================


@pytest.mark.parametrize("path", DOCKERFILES, ids=rel)
def test_dockerfile_copy_sources_exist_and_reach_the_build_context(path):
    sources = copy_sources(path)
    assert sources
    for source in sources:
        assert not source.startswith(("/", "..")), f"{source} is outside the build context"
        assert (ROOT / source).exists(), f"{rel(path)} copies {source}, which does not exist"
        assert not docker_ignored(source.rstrip("/")), f"{rel(path)} copies {source}, which .dockerignore excludes"


@pytest.mark.parametrize("path", DOCKERFILES, ids=rel)
def test_dockerfiles_copy_no_environment_file_secret_or_whole_context(path):
    for source in copy_sources(path):
        assert source not in (".", "./", "*"), f"{rel(path)} copies the whole build context"
        assert not re.search(r"(^|/)\.env|\.pem$|\.key$|certs|worker-ca|credentials|\.pfx$|\.p12$", source), source
    for word, rest in dockerfile_instructions(path):
        if word in ("ENV", "ARG"):
            for assignment in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)=(\S*)", rest):
                if _SECRET_NAME.search(assignment[0]):
                    assert assignment[1] in ("", '""'), f"{rel(path)}: {assignment[0]} has a value in the image"


def test_dockerignore_keeps_secrets_data_and_local_state_out_of_images():
    for path in (
        ".git/config", ".venv/pyvenv.cfg", ".tools/pg-password.txt", "infrastructure/nginx/certs/privkey.pem",
        "infrastructure/deployment/worker-ca/internal-ca.pem", "apps/student-desktop/provisioning/securec.config.json",
        "services/backend/.data/securec-dev.sqlite3", "backups/securec-20270101T000000Z.dump", "node_modules/x/index.js",
        "apps/admin-web/node_modules/x/index.js", "apps/admin-web/dist/index.html", "some/dir/server.key",
        "exports/roster-credentials.csv", "docs/evidence/deployment/validation.txt",
    ):
        assert docker_ignored(path), f".dockerignore lets {path} into the build context"
    for path in ("apps/admin-web/src/main.tsx", "packages/shared-types/src/index.ts", "services/backend/app/main.py",
                 "sample-data/practice_exam.json", "package-lock.json"):
        assert not docker_ignored(path), f".dockerignore removes {path}, which an image needs"


# Images whose main process starts as root, and why that is accepted. A new
# Dockerfile without a non-root USER fails until it is listed here with a reason.
RUNS_AS_ROOT = {
    "infrastructure/docker/admin-web.Dockerfile": (
        "the official nginx image: the master process is root and its worker processes run as 'nginx'; "
        "the container is read-only and reachable only from the proxy"
    ),
    "infrastructure/docker/worker.Dockerfile": (
        "the entry point must be root to prepare control groups, then runs the worker as 'worker' with setpriv; "
        "isolate itself is setuid root by design"
    ),
}


def test_images_do_not_run_as_root_unless_the_reason_is_recorded(record_property):
    report = {}
    for path in DOCKERFILES:
        users = [rest for word, rest in dockerfile_instructions(path) if word == "USER"]
        final_user = users[-1] if users else "root"
        report[rel(path)] = final_user
        if final_user in ("root", "0"):
            assert rel(path) in RUNS_AS_ROOT, f"{rel(path)} runs as root and no reason is recorded"
    record_property("image_users", report)
    assert report["infrastructure/docker/backend.Dockerfile"] == "securec"
    entrypoint = shell_code(WORKER_ENTRYPOINT)
    assert entrypoint.count("exec setpriv --reuid=worker --regid=worker --init-groups") == 2
    assert "--no-new-privs" not in entrypoint, "isolate is setuid; no_new_privs would stop it gaining root"


def test_every_image_reference_was_checked_against_its_registry():
    references = base_images()
    unchecked = {ref: files for ref, files in references.items() if ref not in VERIFIED_IMAGE_REFERENCES}
    assert not unchecked, f"image references that nobody checked on the registry: {unchecked}"
    for reference in references:
        tag = reference.rsplit(":", 1)[-1] if ":" in reference.split("/")[-1] else ""
        assert tag and tag != "latest", f"{reference} is not pinned to a tag"


def test_images_built_here_are_tagged_and_only_the_backend_is_shared():
    built = [(n, s["image"]) for n, s in services(PROD_COMPOSE).items() if "build" in s]
    assert sorted(built) == [("admin-web", "securec/admin-web:0.1.0"), ("api", "securec/backend:0.1.0"),
                             ("internal", "securec/backend:0.1.0"), ("scheduler", "securec/backend:0.1.0")]
    assert services(WORKER_COMPOSE)["worker"]["image"] == "securec/worker:0.1.0"


def test_worker_image_pins_isolate_by_tag_and_commit():
    text = read(WORKER_DOCKERFILE)
    ref = re.search(r"^ARG ISOLATE_REF=(\S+)$", text, re.M).group(1)
    commit = re.search(r"^ARG ISOLATE_COMMIT=(\S+)$", text, re.M).group(1)
    # Checked against https://github.com/ioi/isolate with `git ls-remote --tags` on 2026-11-26.
    assert (ref, commit) == ("v2.7", "8f185bb37f3f23e29b33b0c7727c91c13429abe3")
    major, minor = (int(part) for part in ref.lstrip("v").split(".")[:2])
    assert (major, minor) >= (2, 1), "before 2.1 the compiler's CPU time is charged to the program run in the same box"
    code = "\n".join(f"{word} {rest}" for word, rest in dockerfile_instructions(WORKER_DOCKERFILE))
    assert '"${actual}" != "${ISOLATE_COMMIT}"' in code, "the build must fail when the tag has moved"
    assert "libseccomp-dev" in code and "libseccomp2" in code and "libcap-dev" in code and "libcap2" in code
    assert "chmod 4755 /usr/local/bin/isolate" in code
    assert "isolate-cg-keeper" not in code, "the keeper cannot delegate control groups inside a container"
    assert 'ENTRYPOINT ["/usr/local/bin/worker-entrypoint.sh"]' in code


def test_isolate_configuration_matches_entry_point_and_compose_files():
    settings = {}
    for line in read(ISOLATE_CONF).splitlines():
        if not line or line.startswith("#"):
            continue
        assert len(line) < 1024 and re.fullmatch(r"[a-z0-9_.]+ = \S+", line), f"isolate cannot read: {line!r}"
        key, _, value = line.partition(" = ")
        settings[key] = value
    # Keys isolate 2.7 knows (config.c); an unknown key stops isolate.
    assert set(settings) <= {"box_root", "lock_root", "cg_root", "first_uid", "first_gid", "num_boxes",
                             "restricted_init", "subid_user", "syscall_flags"}
    assert {"box_root", "lock_root", "cg_root", "first_uid", "first_gid", "num_boxes"} <= set(settings)
    assert "subid_user" not in settings, "isolate refuses subid_user together with first_uid/first_gid"
    assert not settings["cg_root"].startswith("auto:"), "there is no isolate-cg-keeper in the container"
    entrypoint = read(WORKER_ENTRYPOINT)
    assert 'CGROUP_FS=/sys/fs/cgroup' in entrypoint and 'ISOLATE_CG="${CGROUP_FS}/isolate"' in entrypoint
    assert settings["cg_root"] == "/sys/fs/cgroup/isolate"
    assert "COPY infrastructure/docker/isolate.conf /usr/local/etc/isolate" in read(WORKER_DOCKERFILE)
    assert 'ISOLATE_CONFIG=/usr/local/etc/isolate' in entrypoint
    for path in (WORKER_COMPOSE, DEV_COMPOSE):
        mounts = {t.split(":")[0]: t.split(":")[1].split(",") for t in tmpfs_strings(services(path)["worker"]) if ":" in t}
        options = mounts[settings["box_root"]]
        assert "exec" in options, f"{rel(path)}: compiled programs must be executable in the box directory"
        assert "mode=0755" in options, f"{rel(path)}: the box directory must be writable by root only"
        assert any(o.startswith("size=") for o in options), f"{rel(path)}: the box directory must be size-limited"
    concurrency = int(re.search(r":-(\d+)", environment(services(WORKER_COMPOSE)["worker"])["SECUREC_WORKER_CONCURRENCY"]).group(1))
    assert concurrency <= int(settings["num_boxes"])
    assert int(settings["first_uid"]) > 10002, "box UIDs must not collide with the worker user"


def test_worker_entry_point_prepares_control_groups_before_dropping_privileges():
    code = shell_code(WORKER_ENTRYPOINT)
    order = [
        code.index("grep -qx '0::/' /proc/self/cgroup"),
        code.index('mkdir -p "${WORKER_CG}" "${ISOLATE_CG}"'),
        code.index('> "${WORKER_CG}/cgroup.procs"'),
        code.index('enable_memory_for_children "${CGROUP_FS}"'),
        code.index('enable_memory_for_children "${ISOLATE_CG}"'),
        code.index("exec setpriv"),
    ]
    assert order == sorted(order)
    assert "set -eu" in code


def test_worker_entry_point_refuses_an_unprepared_host_and_a_box_directory_on_disk():
    code = shell_code(WORKER_ENTRYPOINT)
    checks = [
        code.index("/proc/sys/kernel/core_pattern"),
        code.index("/proc/swaps"),
        code.index("/proc/sys/fs/protected_hardlinks"),
        code.index('findmnt -n -o FSTYPE -M "${BOX_ROOT}"'),
        code.index('mkdir -p "${WORKER_CG}" "${ISOLATE_CG}"'),
    ]
    assert checks == sorted(checks), "the host and the box directory are checked before anything is prepared"
    assert 'mkdir -p /run/isolate/locks /var/local/lib/isolate' not in code, "creating the box directory would hide a missing tmpfs"
    assert "isolate-check-environment --execute" not in code and "-e " not in code.split("isolate-check-environment")[-1][:40]
    prepare = read(ROOT / "scripts" / "deploy" / "prepare-worker-host.sh")
    for setting in ("kernel.core_pattern = core", "fs.protected_hardlinks = 1", "swapoff -a", "apport.service"):
        assert setting in prepare, setting


def test_worker_that_refuses_to_start_is_parked_not_restarted_for_ever():
    code = shell_code(WORKER_ENTRYPOINT)
    assert "REFUSED_STATUS=2" in code and 'echo "refused" > "${REFUSED_FILE}"' in code
    assert code.index('if [ "${status}" != "${REFUSED_STATUS}" ]; then') < code.index('echo "refused" > "${REFUSED_FILE}"')
    loop = read(WORKER / "worker" / "scheduler" / "loop.py")
    assert re.search(r"self-test failed\"\)\n\s+return 2", loop), "the worker's exit status for a failed self-test changed"
    worker = services(WORKER_COMPOSE)["worker"]
    assert worker["restart"] == "unless-stopped"
    test = " ".join(worker["healthcheck"]["test"])
    assert "/run/securec-worker.refused" in test and "/run/securec-worker.pid" in test


def test_worker_image_has_a_validation_target_and_isolates_environment_check():
    code = "\n".join(f"{word} {rest}" for word, rest in dockerfile_instructions(WORKER_DOCKERFILE))
    assert "/src/isolate/isolate-check-environment /usr/local/bin/isolate-check-environment" in code
    assert "FROM runtime AS validation" in code and "pytest==" in code
    assert "services/execution-worker/tests /opt/securec/services/execution-worker/tests" in code
    stages = [rest for word, rest in dockerfile_instructions(WORKER_DOCKERFILE) if word == "FROM"]
    assert stages[-1] == "runtime AS production", "the deployed image must be the default (last) target"
    production = code.split("FROM runtime AS production")[1]
    assert "pytest" not in production and "tests" not in production
    entrypoint = shell_code(WORKER_ENTRYPOINT)
    assert "SUITE_DIR=/opt/securec/services/execution-worker" in entrypoint
    assert (WORKER / "tests" / "test_isolate_host.py").is_file()


def test_worker_sources_are_valid_for_the_python_of_the_worker_image():
    """The image runs Debian bookworm's python3, which is 3.11; development used 3.13."""
    stages = [rest.split() for word, rest in dockerfile_instructions(WORKER_DOCKERFILE) if word == "FROM"]
    bases = {parts[2]: parts[0] for parts in stages if len(parts) >= 3}
    # The deployed image is the last stage; follow its "FROM <stage>" back to a real image.
    final_base = stages[-1][0]
    while final_base in bases:
        final_base = bases[final_base]
    assert final_base == "debian:bookworm-slim"
    assert stages[-1][2] == "production" and stages[-1][0] == "runtime"
    assert 'requires-python = ">=3.11"' in read(WORKER / "pyproject.toml")
    for path in sorted((WORKER / "worker").rglob("*.py")):
        ast.parse(read(path), filename=str(path), feature_version=(3, 11))


def test_backend_image_copies_what_the_cli_and_migrations_need():
    code = "\n".join(f"{word} {rest}" for word, rest in dockerfile_instructions(BACKEND_DOCKERFILE))
    for needed in ("services/backend/app ./app", "services/backend/migrations ./migrations",
                   "services/backend/alembic.ini ./alembic.ini", "services/backend/requirements.txt"):
        assert needed in code, needed
    assert "requirements-dev" not in code, "test dependencies do not belong in the production image"
    cli = read(BACKEND / "app" / "cli.py")
    assert 'BACKEND_DIR / "alembic.ini"' in cli and 'BACKEND_DIR / "migrations"' in cli


def test_portal_image_builds_for_a_same_origin_api():
    text = read(ADMIN_DOCKERFILE)
    assert 'ENV VITE_API_BASE_URL=""' in text
    assert "COPY infrastructure/nginx/admin-static.conf /etc/nginx/conf.d/default.conf" in text
    manifest = json.loads(read(ROOT / "apps" / "admin-web" / "package.json"))
    assert manifest["name"] == "@securec/admin-web" and "build" in manifest["scripts"]
    for workspace in re.findall(r"--workspace (\S+)", text):
        names = {json.loads(read(p))["name"] for p in list((ROOT / "apps").glob("*/package.json")) + list((ROOT / "packages").glob("*/package.json"))}
        assert workspace in names, f"{workspace} is not a workspace of this repository"


# =============================================================================
# Workflows
# =============================================================================

WORKFLOW_FILES = sorted(WORKFLOWS.glob("*.yml"))


@pytest.mark.parametrize("path", WORKFLOW_FILES, ids=rel)
def test_workflow_jobs_are_well_formed_and_actions_are_pinned_to_a_version(path):
    document = load_yaml(path)
    assert document.get("permissions") == {"contents": "read"}, "workflows must not get a write token by default"
    for name, job in document["jobs"].items():
        assert "runs-on" in job and job["steps"], name
        for step in job["steps"]:
            assert ("uses" in step) != ("run" in step), f"{name}: a step needs exactly one of 'uses' and 'run'"
            if "uses" in step:
                assert re.fullmatch(r"actions/[a-z-]+@v\d+", step["uses"]), f"{name}: {step['uses']}"
            directory = step.get("working-directory")
            if directory:
                assert (ROOT / directory).is_dir() or "release" in directory, f"{name}: {directory} does not exist"


def test_workflow_commands_refer_to_files_and_scripts_that_exist():
    text = read(WORKFLOWS / "ci.yml") + read(WORKFLOWS / "package.yml")
    for requirement in re.findall(r"-r (\S+\.txt)", text):
        assert (ROOT / requirement).is_file(), requirement
    for dockerfile in re.findall(r"-f (\S+\.Dockerfile)", text):
        assert (ROOT / dockerfile).is_file(), dockerfile
    for script in re.findall(r"(?:sh -n|bash -n|bash) (\S+\.sh)", text):
        assert (ROOT / script).is_file(), script
    for tests in re.findall(r"pytest (tests/\S+)", text):
        assert (ROOT / tests).is_dir(), tests
    root_scripts = json.loads(read(ROOT / "package.json"))["scripts"]
    desktop_scripts = json.loads(read(ROOT / "apps" / "student-desktop" / "package.json"))["scripts"]
    for script in ("typecheck", "test", "build:admin"):
        assert f"npm run {script}" in text and script in root_scripts
    for script in ("build", "test:e2e", "package:win", "package:mac", "package:linux"):
        assert script in desktop_scripts, script
    pinned = dict(re.findall(r"^(pytest|ruff)==(\S+)$", read(BACKEND / "requirements-dev.txt"), re.M))
    for package, version in re.findall(r"\b(pytest|ruff)==([0-9.]+)", text):
        assert version == pinned[package], f"the workflow pins {package}=={version}; the backend uses {pinned[package]}"


def test_ci_runs_this_suite_and_the_sandbox_self_test():
    document = load_yaml(WORKFLOWS / "ci.yml")
    commands = {name: " ; ".join(step.get("run", "") for step in job["steps"]) for name, job in document["jobs"].items()}
    assert "pytest tests/deployment" in commands["deployment"]
    assert "validate-deployment.sh --only config" in commands["deployment"]
    assert "validate-deployment.sh --only nginx" in commands["deployment"]
    assert "--cgroupns=private" in commands["sandbox"] and "selftest" in commands["sandbox"]
    assert "mode=0755" in commands["sandbox"]
    assert "--no-sandbox" not in read(WORKFLOWS / "ci.yml").replace("NOT started with\n      # --no-sandbox", "")


def test_ci_database_service_matches_the_production_database_image():
    document = load_yaml(WORKFLOWS / "ci.yml")
    assert document["jobs"]["backend"]["services"]["postgres"]["image"] == services(PROD_COMPOSE)["db"]["image"]


# =============================================================================
# The validation document
# =============================================================================

RESULT_ITEMS = [
    "Validate Compose configuration",
    "Build the images",
    "Start the required services",
    "Apply database migrations",
    "Verify all health checks",
    "Verify reverse proxy routing",
    "Verify WebSocket forwarding",
    "Verify TLS configuration",
    "Verify private network isolation",
    "Verify production configuration validation",
    "Verify execution-worker isolation",
    "Verify persistent storage",
    "Verify service restart behaviour",
    "Verify database backup and restoration",
    "Verify operation from a second computer",
]
STATUS_WORDS = {
    "Not implemented", "Implemented but untested", "Tested using mocks or simulation", "Tested in development",
    "Tested in production-like deployment", "Validated on physical hardware", "Blocked by external requirements",
    "Failed", "Passed",
}
# A status that says something was run on a container host needs the output that shows it.
STATUSES_THAT_CLAIM_A_RUN = {"Tested in production-like deployment", "Validated on physical hardware", "Failed", "Passed"}


def results_table() -> dict[str, list[str]]:
    """Rows of the results table: item -> cells (number, item, status, how and where, observed)."""
    rows = {}
    for line in read(VALIDATION_DOC).splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) >= 5 and cells[0].isdigit() and cells[2] in STATUS_WORDS:
            rows[cells[1]] = cells
    return rows


def test_results_table_lists_the_fifteen_items():
    assert list(results_table())[:15] == RESULT_ITEMS


def test_every_status_in_the_results_table_is_one_of_the_agreed_words():
    for line in read(VALIDATION_DOC).splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) >= 5 and cells[0].isdigit():
            assert cells[2] in STATUS_WORDS, f"row {cells[0]}: '{cells[2]}' is not one of the agreed status words"


def test_a_status_that_claims_a_run_names_evidence_that_exists():
    """Nobody may write that something was run without the output that shows it."""
    rows = results_table()
    assert len(rows) >= 15
    for item, cells in rows.items():
        if cells[2] not in STATUSES_THAT_CLAIM_A_RUN:
            continue
        evidence = re.findall(r"docs/evidence/deployment/[A-Za-z0-9._-]+\.txt", " ".join(cells))
        assert evidence, f"'{item}' is marked '{cells[2]}' without naming an evidence file"
        for path in evidence:
            assert (ROOT / path).is_file(), f"'{item}': {path} does not exist"
            assert "SIMULATION" not in read(ROOT / path)[:2000], f"'{item}': {path} is a simulation, not a run"


def test_evidence_files_hold_no_credentials():
    """The scripts mask secrets; a file that slipped through must not be committed."""
    folder = ROOT / "docs" / "evidence" / "deployment"
    files = sorted(folder.glob("*.txt"))
    assert files, "no evidence files"
    for path in files:
        text = read(path)
        for line in text.splitlines():
            if "Bearer " in line:
                assert "Bearer [redacted]" in line or "Bearer\\ [redacted]" in line, f"{path.name}: an unmasked token"
            if "One-time password:" in line:
                assert "[redacted]" in line, f"{path.name}: an unmasked password"
        assert not re.search(r"(SECRET_KEY|POSTGRES_PASSWORD|ADMIN_PASSWORD)=(?!\[redacted\]|dev-only|too-short|\s|$)[^\s]", text), (
            f"{path.name}: a secret value"
        )
        assert not re.search(r"\"(credential|instructor_password|admin_password)\"\s*:", text), f"{path.name}: sign-in details"
