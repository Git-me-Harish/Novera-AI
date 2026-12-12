"""users.organization_id and users.role are legacy (phase 6e).

Since memberships, a person's organizations and their role in each come from
organization_memberships, and the organization a request acts in from the
token through the Principal. The old columns stay for one release (written
when an account is created, never read for access) and are then dropped.
This test keeps new code from reading them again:

- ``User.organization_id`` is never used in a query.
- ``User.role`` appears only beside the staff marker (``role == 'platform'``).
- A value annotated ``User`` has its ``.organization_id`` never read, and its
  ``.role`` read only to compare against the staff marker.
"""
import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

# The models define the columns; these files are the only ones allowed to
# touch them, each for the stated reason.
ALLOWED_FILES = {
    "models/user.py": "defines the columns",
    "models/organization.py": "the legacy relationship back to the users",
}
STAFF_MARKERS = {"PLATFORM_ACCOUNT_ROLE", "platform"}
LEGACY = ("organization_id", "role")


def _is_staff_marker(node: ast.AST) -> bool:
    return ((isinstance(node, ast.Name) and node.id in STAFF_MARKERS)
            or (isinstance(node, ast.Constant) and node.value in STAFF_MARKERS))


def _allowed(node: ast.Attribute, parents: dict) -> bool:
    """Only ``role``, and only compared with the staff marker."""
    parent = parents.get(node)
    return (node.attr == "role" and isinstance(parent, ast.Compare)
            and any(_is_staff_marker(n) for n in [parent.left, *parent.comparators]))


def _user_typed_names(function: ast.AST) -> set[str]:
    names = set()
    args = function.args
    for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
        annotation = arg.annotation
        if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
            annotation = ast.parse(annotation.value, mode="eval").body
        if isinstance(annotation, ast.Name) and annotation.id == "User":
            names.add(arg.arg)
    return names


def _violations(source: str, label: str) -> list[str]:
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and node.attr in LEGACY and isinstance(node.value, ast.Name)
                and node.value.id == "User" and not _allowed(node, parents)):
            found.append(f"{label}:{node.lineno}: User.{node.attr}")
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        typed = _user_typed_names(function)
        for node in ast.walk(function):
            if (isinstance(node, ast.Attribute) and node.attr in LEGACY and isinstance(node.ctx, ast.Load)
                    and isinstance(node.value, ast.Name) and node.value.id in typed
                    and not _allowed(node, parents)):
                found.append(f"{label}:{node.lineno}: {node.value.id}.{node.attr} (a User)")
    return found


def test_no_code_reads_the_legacy_user_columns_for_access():
    found = []
    for path in sorted(APP.rglob("*.py")):
        label = path.relative_to(APP).as_posix()
        if label not in ALLOWED_FILES:
            found += _violations(path.read_text(encoding="utf-8"), label)
    assert not found, "Read the membership or the Principal instead:\n" + "\n".join(found)


def test_the_check_catches_a_read():
    sample = "\n".join([
        "from app.models.user import User",
        "def where(user: User):",
        "    staff = user.role == PLATFORM_ACCOUNT_ROLE",
        "    return user.organization_id, user.role",
        "q = User.organization_id == 1",
        "r = User.role == 'platform'",
    ])
    found = _violations(sample, "probe")
    assert [f.split(": ", 1)[1] for f in found] == [
        "User.organization_id", "user.organization_id (a User)", "user.role (a User)"], found
