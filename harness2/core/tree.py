# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The c1..c8 component tree: read, validate, write, diff — parametrised by SurfaceSpec.

Everything that differs between the two agent frameworks is data on `SurfaceSpec` (paths,
caps, frontmatter rules, README seeds) plus a per-surface hooks-schema validator; the shared
logic exists once. The edit contract is omitted-is-inherited: a proposal emits only what it
changes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

Tree = dict[str, str]


RESERVED_SCRIPTS = frozenset({"read_doc.py", "pack.py", "unpack.py"})


_NAME = r"[a-z0-9][a-z0-9_\-]*"


@dataclass(frozen=True)
class SurfaceSpec:
    """The editable surface of one agent framework: paths, caps and per-surface rules."""

    name: str
    always_on: tuple[str, ...]
    always_on_max: int
    always_on_cap_reason: str
    skill_dir: str
    skill_name_rule: str
    trigger_hint: str
    autotrigger_file: str
    trigger_line: str
    subagent_requires_mode: bool
    plugin_dir: str | None
    hooks_file: str | None
    hook_events: frozenset[str] = frozenset()
    compile_skill_scripts: bool = False
    reject_empty_always_on: bool = False
    rules_dir: str | None = None

    stubs: tuple[tuple[str, str], ...] = ()


@lru_cache(maxsize=8)
def _res(
    surface_name: str, skill_dir: str, plugin_dir: str | None, rules_dir: str | None = None
) -> dict[str, re.Pattern]:
    sd = re.escape(skill_dir)
    out = {
        "skill": re.compile(rf"{sd}/({_NAME})/SKILL\.md"),
        "skill_script": re.compile(rf"{sd}/{_NAME}/scripts/[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*"),
        "subagent": re.compile(rf"sub_agents/({_NAME})/AGENT\.md"),
        "script": re.compile(r"scripts/[a-z0-9_][a-z0-9_]*\.py"),
        "script_ref": re.compile(rf"(?:python3?\s+)((?:{sd}/[\w\-]+/)?scripts/[\w.\-]+\.py)"),
    }
    if surface_name == "antigravity":
        out["subagent"] = re.compile(
            rf"(?:sub_agents/({_NAME})/AGENT\.md|(?:\.agents/(?:plugins/{_NAME}/)?|plugins/{_NAME}/)agents/({_NAME})\.md)"
        )
        out["skill_asset"] = re.compile(
            rf"{sd}/{_NAME}/(?:references|resources|examples)/[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*"
        )
        out["mcp_config"] = re.compile(
            rf"(?:\.agents/)?(?:plugins/{_NAME}/)?mcp_config\.json"
        )
        out["manifest"] = re.compile(r"\.agents/(?:skills|plugins)\.json")
        out["hooks"] = re.compile(rf"(?:\.agents/)?(?:plugins/{_NAME}/)?hooks\.json")
    if plugin_dir is not None:
        if surface_name == "antigravity":
            out["plugin"] = re.compile(
                rf"(?:\.agents/)?{re.escape(plugin_dir)}/(?:{_NAME}\.ts|{_NAME}/.+)"
            )
        else:
            out["plugin"] = re.compile(rf"{re.escape(plugin_dir)}/({_NAME})\.ts")
    if rules_dir is not None:
        out["rule"] = re.compile(rf"{re.escape(rules_dir)}/([A-Za-z0-9_\-]+)\.md")
    return out


def _rx(surface: SurfaceSpec) -> dict[str, re.Pattern]:
    rules_dir = surface.rules_dir
    if rules_dir is None and surface.name == "antigravity":
        rules_dir = ".agents/rules"
    return _res(surface.name, surface.skill_dir, surface.plugin_dir, rules_dir)


def normalize_rel(rel: str) -> str:
    """Normalise a relative path, rejecting escapes before it is joined to a directory."""
    r = str(rel).strip().replace("\\", "/")
    if r.startswith("/") or ".." in r.split("/"):
        raise ValueError(f"path escapes the harness: {rel!r}")
    while r.startswith("./"):
        r = r[2:]
    return r.strip("/")


def is_allowed(surface: SurfaceSpec, rel: str) -> bool:
    """Whether this path is on the editable surface. A predicate: it never raises."""
    try:
        rel = normalize_rel(rel)
    except ValueError:
        return False
    if rel in surface.always_on:
        return True
    if surface.hooks_file is not None and rel == surface.hooks_file:
        return True
    r = _rx(surface)
    for key in (
        "skill",
        "skill_script",
        "skill_asset",
        "subagent",
        "script",
        "rule",
        "mcp_config",
        "manifest",
        "hooks",
        "plugin",
    ):
        if key in r and r[key].fullmatch(rel):
            return True
    return False


def skill_names(surface: SurfaceSpec, tree: Tree) -> list[str]:
    rx = _rx(surface)["skill"]
    return sorted({m.group(1) for rel in tree if (m := rx.fullmatch(rel))})


def subagent_names(surface: SurfaceSpec, tree: Tree) -> list[str]:
    rx = _rx(surface)["subagent"]
    return sorted(
        {
            next(g for g in m.groups() if g is not None)
            for rel in tree
            if (m := rx.fullmatch(rel))
        }
    )


def rule_names(surface: SurfaceSpec, tree: Tree) -> list[str]:
    rx = _rx(surface).get("rule")
    if rx is None:
        return []
    return sorted({m.group(1) for rel in tree if (m := rx.fullmatch(rel))})


def _stub_paths(surface: SurfaceSpec) -> frozenset[str]:
    return frozenset(rel for rel, _ in surface.stubs)


def read_tree(surface: SurfaceSpec, d: Path | str, *, rejected: list[str] | None = None) -> Tree:
    """rel -> content for every file on the editable surface, README stubs excluded.

    Pass `rejected` to collect paths that exist on disk but are off the surface.
    """
    d = Path(d)
    out: Tree = {}
    if not d.is_dir():
        return out
    stubs = _stub_paths(surface)
    for p in sorted(d.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts:
            continue
        rel = p.relative_to(d).as_posix()
        if rel in stubs:
            continue
        if not is_allowed(surface, rel):
            if rejected is not None:
                rejected.append(rel)
            continue
        out[rel] = p.read_text(encoding="utf-8", errors="replace")
    return out


def is_tree(surface: SurfaceSpec, d: Path | str) -> bool:
    d = Path(d)
    return d.is_dir() and any((d / a).is_file() for a in surface.always_on)


def write_tree(surface: SurfaceSpec, tree: Tree, dest: Path | str, *, stubs: bool = True) -> Path:
    """Materialise an exact editable tree, with always-on files and optional stubs present.

    Files outside the editable surface are preserved; editable files already there are not.
    """
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    stub_set = _stub_paths(surface)
    for p in sorted(dest.rglob("*"), reverse=True):
        if not p.is_file():
            continue
        rel = p.relative_to(dest).as_posix()
        if is_allowed(surface, rel) or rel in stub_set:
            p.unlink()
    auto_always_on = (
        (surface.always_on[0],)
        if (surface.name == "antigravity" and surface.always_on)
        else surface.always_on
    )
    for a in auto_always_on:
        p = dest / a
        p.parent.mkdir(parents=True, exist_ok=True)
        if a not in tree and not p.exists():
            p.write_text("", encoding="utf-8")
    for rel, content in tree.items():
        p = dest / normalize_rel(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    if stubs:
        for rel, body in surface.stubs:
            p = dest / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if not p.exists():
                p.write_text(body, encoding="utf-8")
    return dest


def always_on_text(surface: SurfaceSpec, tree: Tree) -> str:
    if surface.name == "antigravity":
        return "\n\n".join(tree[a] for a in surface.always_on if a in tree)
    return "\n\n".join(tree.get(a, "") for a in surface.always_on)


def autotrigger(surface: SurfaceSpec, tree: Tree, *, always_on_max: int | None = None) -> list[str]:
    """Give every skill a trigger line in always-on text; return the names repaired.

    A line that would push the body over the always-on cap is skipped instead.
    """
    cap = surface.always_on_max if always_on_max is None else always_on_max
    body = always_on_text(surface, tree)
    fixed: list[str] = []
    for name in skill_names(surface, tree):
        if name in body:
            continue
        fm = tree.get(f"{surface.skill_dir}/{name}/SKILL.md", "")[:600]
        m = re.search(r"^description:\s*(.+)$", fm, re.M)
        desc = m.group(1).strip().rstrip(".") if m else f"the {name} workflow applies"
        line = surface.trigger_line.format(name=name, desc=desc)
        cur = tree.get(surface.autotrigger_file, "")
        if len(always_on_text(surface, tree)) + len(line) + 2 > cap:
            continue
        tree[surface.autotrigger_file] = (cur.rstrip() + "\n" + line) if cur.strip() else line
        body = always_on_text(surface, tree)
        fixed.append(name)
    return fixed


def _check_hook_handler(hf: str | None, loc: str, h: Any, errs: list[str]) -> None:
    if not isinstance(h, dict):
        errs.append(f"{hf}: {loc} hook handler must be an object")
        return
    htype = h.get("type", "command")
    if htype != "command":
        errs.append(
            f'{hf}: {loc} hook type must be "command" — '
            f"async/prompt/agent hooks are skipped as 'not supported yet'"
        )
    elif not str(h.get("command", "")).strip():
        errs.append(f"{hf}: {loc} has an empty `command`")
    if "timeout" in h and not isinstance(h["timeout"], (int, float)):
        errs.append(f"{hf}: {loc} timeout must be a number")


_AGY_GROUPED_HOOK_EVENTS = frozenset({"PreToolUse", "PostToolUse"})
_AGY_FLAT_HOOK_EVENTS = frozenset({"SessionStart", "PreInvocation", "PostInvocation", "Stop"})


def check_antigravity_hooks(surface: SurfaceSpec, src: str, errs: list[str]) -> None:
    """Validate Antigravity hooks.json against the schema Antigravity supports."""
    hf = surface.hooks_file
    try:
        doc = json.loads(src)
    except json.JSONDecodeError as exc:
        errs.append(f"{hf} is not valid JSON: {exc}")
        return
    if not isinstance(doc, dict) or not doc:
        errs.append(f"{hf} must be a non-empty JSON object")
        return

    if any(k in surface.hook_events for k in doc):
        errs.append(
            f'{hf}: top-level keys must be named hook entries (e.g. {{"my-hook": {{...}}}}), '
            f"not bare event names"
        )
        return

    hook_configs = doc

    for hook_name, hook_spec in hook_configs.items():
        if not isinstance(hook_spec, dict):
            errs.append(f"{hf}: hook entry {hook_name!r} must be an object")
            continue
        for event, entries in hook_spec.items():
            if event == "enabled":
                if not isinstance(entries, bool):
                    errs.append(f"{hf}: {hook_name}.enabled must be a boolean")
                continue
            if event not in surface.hook_events:
                errs.append(
                    f"{hf}: unknown event {event!r}; the framework dispatches "
                    f"{', '.join(sorted(surface.hook_events))} (PascalCase)"
                )
                continue
            if not isinstance(entries, list):
                errs.append(f"{hf}: {event} must map to a LIST of entries")
                continue
            for i, entry in enumerate(entries):
                if not isinstance(entry, dict):
                    errs.append(f"{hf}: {event}[{i}] must be an object")
                    continue
                if event in _AGY_GROUPED_HOOK_EVENTS:
                    if not isinstance(entry.get("hooks"), list):
                        errs.append(
                            f"{hf}: {event}[{i}] must use grouped {{matcher, hooks: [...]}} schema"
                        )
                        continue
                    for h in entry["hooks"]:
                        _check_hook_handler(hf, f"{event}[{i}]", h, errs)
                elif event in _AGY_FLAT_HOOK_EVENTS:
                    if "hooks" in entry:
                        errs.append(
                            f"{hf}: {event}[{i}] must use a flat handler list "
                            f"(no `hooks` wrapper)"
                        )
                        continue
                    if "command" not in entry:
                        errs.append(f"{hf}: {event}[{i}] must contain 'command'")
                        continue
                    _check_hook_handler(hf, f"{event}[{i}]", entry, errs)
                elif "hooks" in entry:
                    if not isinstance(entry["hooks"], list):
                        errs.append(f"{hf}: {event}[{i}] needs a `hooks` list")
                        continue
                    for h in entry["hooks"]:
                        _check_hook_handler(hf, f"{event}[{i}]", h, errs)
                elif "command" in entry:
                    _check_hook_handler(hf, f"{event}[{i}]", entry, errs)
                else:
                    errs.append(f"{hf}: {event}[{i}] must contain 'hooks' or 'command'")


def check_hooks(surface: SurfaceSpec, src: str, errs: list[str]) -> None:
    """Validate the hooks file against the schema the framework dispatches; a malformed one
    never fires rather than erroring, so the shape is enforced where the proposer sees it.
    """
    if surface.name == "antigravity":
        check_antigravity_hooks(surface, src, errs)
        return
    hf = surface.hooks_file
    try:
        doc = json.loads(src)
    except json.JSONDecodeError as exc:
        errs.append(f"{hf} is not valid JSON: {exc}")
        return
    hooks = doc.get("hooks") if isinstance(doc, dict) else None
    if not isinstance(hooks, dict) or not hooks:
        errs.append(f'{hf} needs a top-level {{"hooks": {{"<Event>": [...]}}}} object')
        return
    for event, entries in hooks.items():
        if event not in surface.hook_events:
            errs.append(
                f"{hf}: unknown event {event!r}; the framework dispatches "
                f"{', '.join(sorted(surface.hook_events))} (PascalCase)"
            )
            continue
        if not isinstance(entries, list):
            errs.append(f"{hf}: {event} must map to a LIST of matcher entries")
            continue
        for i, entry in enumerate(entries):
            if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
                errs.append(f"{hf}: {event}[{i}] needs a `hooks` list")
                continue
            for h in entry["hooks"]:
                if not isinstance(h, dict) or h.get("type") != "command":
                    errs.append(
                        f'{hf}: {event}[{i}] hook type must be "command" — '
                        f"async/prompt/agent hooks are skipped as 'not supported yet'"
                    )
                elif not str(h.get("command", "")).strip():
                    errs.append(f"{hf}: {event}[{i}] has an empty `command`")


def _py_compiles(rel: str, src: str, errs: list[str]) -> None:
    try:
        compile(src, rel, "exec")
    except (SyntaxError, ValueError) as exc:
        detail = (
            f"{type(exc).__name__}: {exc.msg} (line {exc.lineno})"
            if isinstance(exc, SyntaxError)
            else f"{type(exc).__name__}: {exc}"
        )
        errs.append(f"{rel} does not compile: {detail[:160]}")


def check_rules(surface: SurfaceSpec, tree: Tree, errs: list[str]) -> list[str]:
    """Append every rule problem; return the rule names."""
    rules = rule_names(surface, tree)
    rules_dir = surface.rules_dir or (".agents/rules" if surface.name == "antigravity" else None)
    if rules_dir is None:
        return []
    for name in rules:
        rel = f"{rules_dir}/{name}.md"
        src = tree.get(rel, "")
        if len(src.encode("utf-8")) > surface.always_on_max:
            errs.append(
                f"{rel} is {len(src.encode('utf-8'))} bytes, over the {surface.always_on_max} cap; "
                f"rule files must remain concise to avoid context bloat"
            )
    return rules


def _check_skills(surface: SurfaceSpec, tree: Tree, body: str, errs: list[str]) -> list[str]:
    """Append every skill-frontmatter and untriggered-skill problem; return the skill names."""
    skills = skill_names(surface, tree)
    r = _rx(surface)
    rules_dir = getattr(surface, "rules_dir", None) or (".agents/rules" if surface.name == "antigravity" else None)
    rule_texts = [tree[f"{rules_dir}/{rn}.md"] for rn in rule_names(surface, tree)] if (rules_dir and "rule" in r) else []
    all_trigger_text = body + "\n" + "\n".join(rule_texts)
    for name in skills:
        fm = tree[f"{surface.skill_dir}/{name}/SKILL.md"][:600]
        if not re.search(r"^description:\s*\S", fm, re.M):
            errs.append(
                f"{surface.skill_dir}/{name}/SKILL.md needs a `description:` in its "
                f"frontmatter, or the skill is dropped SILENTLY at load"
            )
        m_name = re.search(r"^name:\s*(\S+)\s*$", fm, re.M)
        if surface.skill_name_rule == "must_match":
            if not (m_name and m_name.group(1) == name):
                errs.append(
                    f"{surface.skill_dir}/{name}/SKILL.md needs frontmatter "
                    f"`name: {name}` matching its directory (a mismatch is dropped "
                    f"SILENTLY at load)"
                )
        elif m_name and m_name.group(1) != name:
            errs.append(
                f"{surface.skill_dir}/{name}/SKILL.md frontmatter `name: "
                f"{m_name.group(1)}` OVERRIDES the directory name at load, so every "
                f"trigger line naming `{name}` stops matching; drop the `name:` line "
                f"or make it `name: {name}`"
            )
        if name not in all_trigger_text:
            errs.append(
                f"skill '{name}' is never named in the always-on text, so the agent "
                f"will not know to invoke it — an untriggered skill is dead weight. "
                + surface.trigger_hint.format(name=name)
            )
    return skills


def check_mcp_config(rel: str, src: str, errs: list[str]) -> None:
    """Validate Antigravity mcp_config.json schema (Stdio and Streamable HTTP transports)."""
    try:
        doc = json.loads(src)
    except json.JSONDecodeError as exc:
        errs.append(f"{rel} is not valid JSON: {exc}")
        return
    if not isinstance(doc, dict) or not isinstance(doc.get("mcpServers"), dict):
        errs.append(f'{rel} must be a JSON object with a top-level "mcpServers" dict')
        return
    for server_name, spec in doc["mcpServers"].items():
        if not isinstance(spec, dict):
            errs.append(f"{rel}: mcpServers.{server_name} must be an object")
            continue
        has_command = "command" in spec
        has_url = "url" in spec or "serverUrl" in spec
        if not has_command and not has_url:
            errs.append(
                f'{rel}: mcpServers.{server_name} must specify either "command" '
                f'or "url"/"serverUrl"'
            )
            continue
        if has_command:
            cmd = spec.get("command")
            if not isinstance(cmd, str) or not cmd.strip():
                errs.append(f"{rel}: mcpServers.{server_name}.command must be a non-empty string")
            if "args" in spec and not isinstance(spec["args"], list):
                errs.append(f"{rel}: mcpServers.{server_name}.args must be a list")
            if "env" in spec and not isinstance(spec["env"], dict):
                errs.append(f"{rel}: mcpServers.{server_name}.env must be a dict")
        if has_url:
            for url_key in ("url", "serverUrl"):
                if url_key not in spec:
                    continue
                url_val = spec.get(url_key)
                if not isinstance(url_val, str) or not url_val.strip().startswith(
                    ("http://", "https://")
                ):
                    errs.append(
                        f"{rel}: mcpServers.{server_name}.{url_key} must be a non-empty "
                        f"string starting with http:// or https://"
                    )
                else:
                    clean_path = url_val.strip().split("?", 1)[0].split("#", 1)[0].rstrip("/")
                    if clean_path.endswith("/sse"):
                        errs.append(
                            f"{rel}: mcpServers.{server_name}.{url_key} ends with /sse; "
                            f"legacy HTTP+SSE transport is unsupported in Antigravity "
                            f"(use Streamable HTTP /mcp or a Stdio bridge)"
                        )


def check_json_manifest(rel: str, src: str, errs: list[str]) -> None:
    """Validate .agents/skills.json or .agents/plugins.json manifest structure."""
    try:
        doc = json.loads(src)
    except json.JSONDecodeError as exc:
        errs.append(f"{rel} is not valid JSON: {exc}")
        return
    if not isinstance(doc, dict):
        errs.append(f"{rel} must be a JSON object")
        return
    for key in ("entries", "inherits"):
        if key not in doc:
            continue
        val = doc[key]
        if not isinstance(val, list):
            errs.append(f"{rel}: {key!r} must be a list")
            continue
        for i, item in enumerate(val):
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("path"), str)
                or not item["path"].strip()
            ):
                errs.append(
                    f"{rel}: {key}[{i}] must be an object with a non-empty string 'path'"
                )


def check_antigravity_plugins(tree: Tree, errs: list[str]) -> None:
    """Validate native Antigravity plugin structure and manifests."""
    nested_hooks_rx = re.compile(r"^((?:\.agents/)?plugins/[^/]+)/hooks/hooks\.json$")
    plugin_json_rx = re.compile(r"^(?:\.agents/)?plugins/[^/]+/plugin\.json$")
    for rel, src in sorted(tree.items()):
        m_hooks = nested_hooks_rx.fullmatch(rel)
        if m_hooks:
            plugin_dir = m_hooks.group(1)
            errs.append(
                f"{rel}: native Antigravity plugins must place hooks.json at "
                f"{plugin_dir}/hooks.json rather than {plugin_dir}/hooks/hooks.json"
            )
        if plugin_json_rx.fullmatch(rel):
            try:
                doc = json.loads(src)
            except json.JSONDecodeError as exc:
                errs.append(f"{rel} is not valid JSON: {exc}")
                continue
            if not isinstance(doc, dict):
                errs.append(f"{rel} must be a JSON object")


def _check_subagents(
    surface: SurfaceSpec, tree: Tree, allow_subagents: bool, errs: list[str]
) -> list[str]:
    """Append every sub-agent problem; return the sub-agent names."""
    subs = subagent_names(surface, tree)
    if subs and not allow_subagents:
        errs.append(f"sub_agents are not available on this deployment: {subs}")
    rx = _rx(surface)["subagent"]
    for rel in sorted(tree):
        if not rx.fullmatch(rel):
            continue
        fm = tree[rel][:600]
        if surface.subagent_requires_mode and not re.search(r"^mode:\s*subagent\s*$", fm, re.M):
            errs.append(f"{rel} needs frontmatter `mode: subagent`")
        if not re.search(r"^description:\s*\S", fm, re.M):
            errs.append(f"{rel} needs a `description:`")
    return subs


def _check_script_refs(
    surface: SurfaceSpec,
    tree: Tree,
    r: dict[str, re.Pattern],
    reserved_scripts: frozenset[str] | set[str],
    errs: list[str],
) -> None:
    """Append a problem for every script a skill or always-on file invokes but does not ship."""
    have = {rel for rel in tree if r["script"].fullmatch(rel) or r["skill_script"].fullmatch(rel)}
    for rel, src in tree.items():
        if not (r["skill"].fullmatch(rel) or rel in surface.always_on):
            continue
        for ref in r["script_ref"].findall(src):
            if ref.rsplit("/", 1)[-1] in reserved_scripts:
                continue
            if ref not in have:
                errs.append(f"{rel} invokes `{ref}` but that file is not in the harness")


def validate(
    surface: SurfaceSpec,
    tree: Tree,
    *,
    allow_subagents: bool = True,
    always_on_max: int | None = None,
    reserved_scripts: frozenset[str] | set[str] = RESERVED_SCRIPTS,
) -> dict:
    """Raise ValueError listing every problem; return a census of the validated tree."""
    errs: list[str] = []
    r = _rx(surface)
    cap = surface.always_on_max if always_on_max is None else always_on_max
    body = always_on_text(surface, tree)

    if len(body) > cap:
        errs.append(
            f"always-on content is {len(body)} chars, over the {cap} cap; "
            f"{surface.always_on_cap_reason}"
        )
    if surface.name == "antigravity":
        for a in surface.always_on:
            if a in tree and len(tree[a].encode("utf-8")) > cap:
                errs.append(
                    f"{a} is {len(tree[a].encode('utf-8'))} bytes, over the {cap} cap; "
                    f"{surface.always_on_cap_reason}"
                )
    if surface.reject_empty_always_on and not body.strip():
        errs.append(
            f"{surface.always_on[0]} is empty — it is the only always-on file on "
            f"this framework, so an empty one is a harness that does not exist"
        )

    skills = _check_skills(surface, tree, body, errs)
    subs = _check_subagents(surface, tree, allow_subagents, errs)
    rules = check_rules(surface, tree, errs) if "rule" in r else []

    for rel, src in tree.items():
        if r["script"].fullmatch(rel) or (
            surface.compile_skill_scripts
            and r["skill_script"].fullmatch(rel)
            and rel.endswith(".py")
        ):
            _py_compiles(rel, src, errs)

    if surface.name == "antigravity":
        for rel in sorted(tree):
            if r["hooks"].fullmatch(rel):
                check_hooks(surface, tree[rel], errs)
            if r["mcp_config"].fullmatch(rel):
                check_mcp_config(rel, tree[rel], errs)
            if r["manifest"].fullmatch(rel):
                check_json_manifest(rel, tree[rel], errs)
        check_antigravity_plugins(tree, errs)
    elif surface.hooks_file is not None and surface.hooks_file in tree:
        check_hooks(surface, tree[surface.hooks_file], errs)

    _check_script_refs(surface, tree, r, reserved_scripts, errs)

    if errs:
        raise ValueError(" | ".join(errs))
    out = {
        "always_on_chars": len(body),
        "n_files": len(tree),
        "skills": len(skills),
        "sub_agents": len(subs),
        "scripts": sum(1 for rel in tree if r["script"].fullmatch(rel)),
    }
    if "rule" in r:
        out["rules"] = len(rules)
    if surface.plugin_dir is not None:
        out["plugins"] = sum(1 for rel in tree if r["plugin"].fullmatch(rel))
    if surface.hooks_file is not None:
        if surface.name == "antigravity":
            out["hooks"] = 1 if any(r["hooks"].fullmatch(rel) for rel in tree) else 0
        else:
            out["hooks"] = 1 if surface.hooks_file in tree else 0
    return out


validate_tree = validate


def diff_summary(surface: SurfaceSpec, before: Tree, after: Tree) -> dict:
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    modified = sorted(rel for rel in set(before) & set(after) if before[rel] != after[rel])
    return {
        "added": added,
        "removed": removed,
        "modified": modified,
        "always_on_char_delta": (
            len(always_on_text(surface, after)) - len(always_on_text(surface, before))
        ),
    }


def diversity(trees: dict[str, Tree]) -> dict:
    """Pairwise line-Jaccard over candidate trees, so collapse to one body is visible."""
    names = sorted(trees)
    if len(names) < 2:
        return {"n": len(names), "n_distinct": len(names), "mean_line_jaccard": 1.0}

    def lines(t: Tree) -> set[str]:
        return {f"{rel}:{ln}" for rel, c in t.items() for ln in c.splitlines() if ln.strip()}

    sets = {n: lines(trees[n]) for n in names}
    sims = []
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            u = sets[a] | sets[b]
            sims.append(len(sets[a] & sets[b]) / len(u) if u else 1.0)
    distinct = len({tuple(sorted(t.items())) for t in trees.values()})
    return {
        "n": len(names),
        "n_distinct": distinct,
        "mean_line_jaccard": round(sum(sims) / len(sims), 4),
    }
