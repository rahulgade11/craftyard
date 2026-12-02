"""Availability and byte provenance, not execution, of selected workflow skills."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from readiness_io import LookupFailure, check, git_output, read_bytes, read_text


SKILLS = (
    "spec-writing", "implementation-planning", "issue-creation", "project-workflow",
    "factory-run", "pr-creation", "pr-review", "change-validation",
    "premerge-review-routing",
)
REVISION = r"(?:[0-9a-f]{40}|[0-9a-f]{64})"
SKILL_LINK = re.compile(
    r"https://github\.com/rahulgade11/shared-agent-skills/blob/"
    r"([^/\s)]+)/skills/([a-z-]+)/SKILL\.md"
)
RESTORE = (
    "Restore the selected skill and its Markdown companions from the required shared-agent-skills "
    "revision using trusted local Git objects, and repair its installation manifest separately. "
    "Do not substitute another revision; this diagnostic never fetches or installs."
)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def select_revision(name, sources, observed):
    # Repository requirements outrank global/session links. Within a source,
    # explicit pins win regardless of floating link order.
    for source, content in sources:
        refs = {ref for ref, skill in SKILL_LINK.findall(content) if skill == name}
        pins = {ref for ref in refs if re.fullmatch(REVISION, ref)}
        if len(pins) > 1:
            raise ValueError("Conflicting explicit skill pins")
        if pins:
            return pins.pop(), source + "_pin"
    return observed, "installed_revision"


def collect_instructions(root, env):
    home = Path(env.get("HOME") or Path.home())
    paths = (
        ("repository", root / "AGENTS.md"),
        ("factory", home / ".factory/AGENTS.md"),
        ("session", home / ".local/share/agent-skills/session-instructions.md"),
    )
    checks, sources = [], []
    for name, path in paths:
        try:
            content = read_bytes(path)
            text = content.decode("utf-8")
            if not text.strip():
                raise ValueError("Empty required instructions")
        except (OSError, UnicodeError, ValueError):
            checks.append(check(
                "instructions." + name, "blocked",
                "Required instructions are missing, unreadable or malformed",
                "Restore readable UTF-8 instructions at " + str(path) + " before dependent work.",
                {"path": str(path), "required": True},
            ))
        else:
            sources.append((name, text))
            checks.append(check(
                "instructions." + name, "pass", "Required instructions are available; not executed",
                details={"path": str(path), "required": True, "sha256": digest(content)},
            ))
    if any(item["status"] == "blocked" for item in checks):
        return [*checks, check(
            "skills", "blocked", "Skill assessment stopped: required instructions unavailable",
            "Restore the blocked instructions and rerun; no substitute instructions were selected.",
        )]
    return [*checks, *collect_skills(root, home, env, sources)]


def load_manifest(path):
    manifest = json.loads(read_text(path))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("skills"), dict):
        raise ValueError("Malformed skill manifest")
    return manifest["skills"]


def trusted_files(shared, name, revision, env):
    # The trusted tree, never the manifest, defines the instruction population.
    if git_output(shared, ["cat-file", "-t", revision], env) != "commit":
        raise ValueError("Required revision is not a commit")
    prefix = "skills/" + name + "/"
    tree = git_output(shared, ["ls-tree", "-r", "-z", revision, "--", prefix], env, raw=True)
    files = {}
    for record in tree.split(b"\0"):
        if not record:
            continue
        metadata, path = record.decode("utf-8").split("\t", 1)
        mode, kind, oid = metadata.split()
        relative = path.removeprefix(prefix)
        if not relative.endswith(".md"):
            continue
        if (mode not in ("100644", "100755") or kind != "blob"
                or not path.startswith(prefix) or PurePosixPath(relative).is_absolute()
                or ".." in PurePosixPath(relative).parts):
            raise ValueError("Invalid trusted instruction tree")
        files[relative] = oid
    if "SKILL.md" not in files or len(files) > 64:
        raise ValueError("Required skill or bounded companions unavailable")
    entry = git_output(shared, ["cat-file", "blob", files["SKILL.md"]], env, raw=True).decode("utf-8")
    # A companion linked by the trusted entry point cannot disappear from the
    # obligation just because it is absent from both the tree and manifest.
    for link in re.findall(r"\]\(([^)\s]+\.md)(?:#[^)\s]*)?\)", entry):
        if "://" not in link and link not in files:
            raise ValueError("Required companion is absent from trusted objects")
    return files


def inspect_skill(shared, installed, name, entry, sources, env):
    revision = entry.get("revision") if isinstance(entry, dict) else None
    observed = revision if isinstance(revision, str) and re.fullmatch(REVISION, revision) else None
    try:
        required, selection = select_revision(name, sources, observed)
    except ValueError:
        return check("skill." + name, "blocked", "Conflicting required skill revisions", RESTORE)
    details = {
        "required_revision": required, "observed_revision": observed,
        "selection": selection, "workflow_executed": False, "files": [],
    }
    if not isinstance(entry, dict):
        return check("skill." + name, "blocked", "Selected skill is absent from the manifest", RESTORE, details)
    if observed is None:
        return check("skill." + name, "blocked", "Manifest skill revision is malformed", RESTORE, details)
    try:
        expected_files = trusted_files(shared, name, required, env)
    except ValueError:
        return check("skill." + name, "blocked", "Required skill instructions absent from local objects",
                     RESTORE, details)
    declared_files = entry.get("files")
    if not isinstance(declared_files, dict):
        return check("skill." + name, "blocked", "Manifest skill file metadata is malformed", RESTORE, details)
    for relative, oid in sorted(expected_files.items()):
        expected = digest(git_output(shared, ["cat-file", "blob", oid], env, raw=True))
        try:
            actual = digest(read_bytes(installed / name / relative))
        except (OSError, ValueError):
            actual = None
        declared = declared_files.get(relative)
        matches = actual == expected and declared == expected
        details["files"].append({
            "path": relative, "expected_sha256": expected, "observed_sha256": actual,
            "manifest_matches_expected": declared == expected,
            "status": "pass" if matches else "blocked",
        })
    ready = observed == required and all(item["status"] == "pass" for item in details["files"])
    return check(
        "skill." + name, "pass" if ready else "blocked",
        "Installed revision and instruction bytes match trusted local objects; not executed" if ready
        else "Installed revision or required instruction bytes do not match trusted local objects",
        "" if ready else RESTORE, details,
    )


def collect_skills(root, home, env, sources):
    try:
        entries = load_manifest(home / ".local/share/agent-skills/manifest.json")
    except (OSError, UnicodeError, ValueError, RecursionError):
        return [check(
            "skills", "blocked", "Skill manifest is missing, unreadable or malformed",
            "Restore readable valid JSON at ~/.local/share/agent-skills/manifest.json, "
            "with selected skill revisions and file hashes; then rerun.",
        )]
    # Do not accept an arbitrary checkout path supplied by an unverified manifest.
    candidates = (home / "shared-agent-skills", root.parent / "shared-agent-skills")
    checks = []
    try:
        shared = next((path for path in candidates if (path / ".git").exists()), candidates[0])
        resolved = Path(git_output(shared, ["rev-parse", "--show-toplevel"], env)).resolve()
        if resolved != shared.resolve():
            raise LookupFailure("Trusted shared checkout lookup failed")
        for name in SKILLS:
            try:
                checks.append(inspect_skill(
                    shared, home / ".factory/skills", name, entries.get(name), sources, env,
                ))
            except LookupFailure as error:
                # Entry shape/revision was checked before any skill Git lookup.
                observed = entries[name]["revision"]
                required, selection = select_revision(name, sources, observed)
                return [*checks, check("skill." + name, "blocked", str(error), RESTORE, {
                    "required_revision": required, "observed_revision": observed,
                    "selection": selection, "workflow_executed": False,
                })]
    except LookupFailure as error:
        # Stop at the first unavailable Git prerequisite, including timeouts.
        return [*checks, check("skills", "blocked", str(error), RESTORE)]
    except (OSError, UnicodeError, ValueError, RecursionError):
        return [*checks, check(
            "skills", "blocked", "Trusted local skill metadata is missing, unreadable or malformed", RESTORE,
        )]
    return checks
