"""Answer keys (golden sets) from the command line.

The review itself happens in the app (Administration → Answer quality).
These commands cover what operators need around it:

    # Carry an already-approved JSONL golden set into a new answer key
    python -m app.evaluation.golden_sets import --org <uuid> --reviewer <admin email> \\
        --file evals/test_evals/golden_questions.jsonl --name "Golden set v2"

    # Draft the missing questions (same as "Draft questions" in the app)
    python -m app.evaluation.golden_sets draft --org <uuid> --set <uuid>

    # Write the approved cases for live_runner / judge / runner
    python -m app.evaluation.golden_sets export --org <uuid> --set <uuid> --output ../artifacts/golden-v2.jsonl

The output contains passages of the organization's documents: keep it in the
protected evaluation store, never in the repository.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select


async def _reviewer(db, organization_id: UUID, email: str):
    from app.models.tenancy import OrganizationMembership
    from app.models.user import User
    from app.services.tenancy import memberships

    user = (await db.execute(
        select(User)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .where(OrganizationMembership.organization_id == organization_id,
               OrganizationMembership.role.in_(("org_admin", "admin")), memberships.usable_clause(),
               func.lower(User.email) == email.strip().lower())
    )).scalar_one_or_none()
    if user is None:
        raise SystemExit("--reviewer must be an administrator of that organization")
    return user


async def _import(args) -> int:
    from app.db.row_security import organization_session
    from app.evaluation.schemas import GoldenExample
    from app.services.evaluation import service

    org = UUID(args.org)
    rows = []
    for number, line in enumerate(Path(args.file).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        example = GoldenExample.model_validate_json(line)
        if example.tenant != str(org):
            raise SystemExit(f"line {number}: example {example.id} belongs to another organization")
        if (example.metadata or {}).get("review_status", "APPROVED").upper() != "APPROVED":
            raise SystemExit(f"line {number}: example {example.id} is not approved; review it in the app instead")
        rows.append(example.model_dump(mode="json"))
    async with organization_session(org) as db:
        user = await _reviewer(db, org, args.reviewer)
        if args.set:
            eval_set = await service.get_set(db, UUID(args.set), org)
        else:
            eval_set = await service.create_set(db, organization_id=org, user_id=user.id, name=args.name or "",
                                                target_size=args.target_size)
        added = await service.import_examples(db, eval_set, rows, user.id,
                                              note=f"Imported from {Path(args.file).name} (approved before this set).")
        print(json.dumps({"set_id": str(eval_set.id), "version": eval_set.version, "imported": added,
                          "skipped_existing": len(rows) - added}))
    return 0


async def _draft(args) -> int:
    from app.db.row_security import organization_session
    from app.services.evaluation import service

    org, set_id = UUID(args.org), UUID(args.set)
    async with organization_session(org) as db:
        eval_set = await service.get_set(db, set_id, org, lock=True)
        service.require_draft(eval_set)
        eval_set.generation = {"state": "running", "heartbeat": service._now().isoformat()}
        await db.commit()
        progress = await service.generate_drafts(db, set_id, org)
        print(json.dumps(progress))
    return 0


async def _export(args) -> int:
    from app.db.row_security import organization_session
    from app.models.evaluation import EvalCase
    from app.services.evaluation import service

    org, set_id = UUID(args.org), UUID(args.set)
    async with organization_session(org) as db:
        eval_set = await service.get_set(db, set_id, org)
        cases = (await db.execute(select(EvalCase).where(EvalCase.set_id == set_id))).scalars().all()
        examples = service.export_examples(eval_set, cases)
    if eval_set.status != "frozen" and not args.allow_draft:
        raise SystemExit("The set is not frozen yet. Freeze it in the app, or pass --allow-draft for a trial run.")
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in examples), encoding="utf-8")
    print(json.dumps({"examples": len(examples), "output": str(output), "status": eval_set.status}))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    imp = sub.add_parser("import", help="add approved JSONL examples to an answer key")
    imp.add_argument("--org", required=True)
    imp.add_argument("--reviewer", required=True, help="email of the administrator recorded as reviewer")
    imp.add_argument("--file", required=True)
    imp.add_argument("--set", help="existing draft set (default: create a new one)")
    imp.add_argument("--name", default="")
    imp.add_argument("--target-size", type=int, default=150)

    draft = sub.add_parser("draft", help="draft the questions still missing")
    draft.add_argument("--org", required=True)
    draft.add_argument("--set", required=True)

    exp = sub.add_parser("export", help="write approved cases as GoldenExample JSONL")
    exp.add_argument("--org", required=True)
    exp.add_argument("--set", required=True)
    exp.add_argument("--output", required=True)
    exp.add_argument("--allow-draft", action="store_true")

    args = parser.parse_args(argv)
    handler = {"import": _import, "draft": _draft, "export": _export}[args.command]
    return asyncio.run(handler(args))


if __name__ == "__main__":
    sys.exit(main())
