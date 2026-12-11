"""Fast repository policy checks that run on every pull request ("Repository checks").

What it enforces:
  * GitHub Actions: read-only default permissions; only the Deploy/Destroy jobs may
    request an OIDC token (to assume an AWS role); third-party actions pinned to a
    full commit SHA; every `run:` block is valid Bash (parsed with `bash -n`, never run).
  * YAML and JSON files parse; Markdown links to local files resolve.
  * No trailing whitespace, files end with a newline, no obvious private keys or
    AWS access keys.

Usage: python3 scripts/check_repository.py   (needs PyYAML and bash on PATH)
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

import yaml

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {
    ".git", ".venv", ".uv-tool", "__pycache__", "node_modules", ".next", ".terraform",
    "local-data", ".mypy_cache", ".ruff_cache", ".pytest_cache",
}
TEXT_SUFFIXES = {".md", ".py", ".yml", ".yaml", ".json", ".toml", ".tf", ".sh"}
# (workflow file, job id) pairs allowed to request `id-token: write`.
OIDC_JOBS = {
    ("deploy.yml", "staging"),
    ("deploy.yml", "production"),
    ("destroy.yml", "destroy"),
}
PINNED = re.compile(r"[^@]+@[0-9a-f]{40}")


def files(root):
    for path in sorted(root.rglob("*")):
        if path.is_file() and not SKIP_DIRS.intersection(path.relative_to(root).parts):
            if path.suffix in TEXT_SUFFIXES or path.name in {".gitignore", ".editorconfig"}:
                yield path


def check_steps(name, steps, errors):
    for index, step in enumerate(steps or [], 1):
        uses = step.get("uses", "")
        if uses and not uses.startswith("./") and not PINNED.fullmatch(uses):
            errors.append(f"{name}: step {index} action is not pinned to a commit SHA: {uses}")
        script = step.get("run")
        if script is not None:
            result = subprocess.run(["bash", "-n"], input=str(script), text=True, capture_output=True)
            if result.returncode:
                errors.append(f"{name}: step {index} run block is not valid Bash")


def check_workflow(path, data, errors):
    name = path.name
    permissions = data.get("permissions")
    if not isinstance(permissions, dict) or any(v != "read" for v in permissions.values()):
        errors.append(f"{name}: top-level permissions must be read-only")
    for job_id, job in (data.get("jobs") or {}).items():
        job_permissions = job.get("permissions")
        if job_permissions is not None and not (
            (name, job_id) in OIDC_JOBS
            and job_permissions == {"contents": "read", "id-token": "write"}
        ):
            errors.append(f"{name}: job {job_id} requests permissions it is not approved for")
        check_steps(f"{name} job {job_id}", job.get("steps"), errors)


def check(root=ROOT):
    errors = []
    if shutil.which("bash") is None:
        return ["bash is required to validate workflow run blocks"]
    for path in files(root):
        relative = path.relative_to(root).as_posix()
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"{relative}: {exc}")
            continue
        if not content.endswith("\n") or any(line != line.rstrip() for line in content.splitlines()):
            errors.append(f"{relative}: missing final newline or trailing whitespace")
        if re.search(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", content):
            errors.append(f"{relative}: private key signature")
        if re.search(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b", content):
            errors.append(f"{relative}: AWS access-key signature")
        try:
            if path.suffix == ".json":
                json.loads(content)
            elif path.suffix in {".yml", ".yaml"} and "/templates/" not in relative:
                # Helm templates are Go templates, validated by `helm lint` in CI instead.
                data = yaml.safe_load(content) or {}
                if relative.startswith(".github/workflows/"):
                    check_workflow(path, data, errors)
                elif relative.startswith(".github/actions/"):
                    check_steps(relative, data.get("runs", {}).get("steps"), errors)
        except (ValueError, yaml.YAMLError) as exc:
            errors.append(f"{relative}: does not parse: {exc}")
        if path.suffix == ".md":
            for target in re.findall(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)", content):
                if re.match(r"[a-zA-Z][\w+.-]*:", target) or target.startswith("#"):
                    continue  # external URL or in-page anchor
                target = unquote(target.split("#", 1)[0].strip("<>"))
                if target and not (path.parent / target).exists():
                    errors.append(f"{relative}: broken local link: {target}")
    return errors


def main():
    errors = check()
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("Repository checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
