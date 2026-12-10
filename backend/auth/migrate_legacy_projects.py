"""Explicitly assign preserved, ownerless legacy workspaces to an existing account."""

from __future__ import annotations

import argparse
import sys

from backend.auth.store import AuthStore
from backend.core.config import load_settings
from backend.workspace.config import load_workspace_config
from backend.workspace.fs_guard import WorkspaceConflictError
from backend.workspace.storage import WorkspaceManager


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True, help="Existing account email to own these projects.")
    parser.add_argument(
        "--project",
        required=True,
        action="append",
        dest="project_ids",
        help="Legacy project ID to assign; repeat for multiple projects.",
    )
    args = parser.parse_args(argv)

    settings = load_settings()
    account = AuthStore(settings.auth_database_path).get_account(args.email.strip().lower())
    if account is None:
        parser.error("No account exists for the supplied email.")
    manager = WorkspaceManager(load_workspace_config())
    project_ids = list(dict.fromkeys(args.project_ids))

    for project_id in project_ids:
        if manager.get_project_owner(project_id) is not None:
            parser.error(f"Project {project_id} already has an owner; no projects were changed.")

    try:
        for project_id in project_ids:
            manager.assign_legacy_project_owner(project_id, account.user.id)
    except WorkspaceConflictError:
        print(
            "A project acquired an owner during migration; review the requested projects before retrying.",
            file=sys.stderr,
        )
        return 1

    print(f"Assigned {len(project_ids)} project(s) to {account.user.email}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
