"""Trigger a historical resync for the tables listed in config/resync.yml.

Default is a DRY RUN: it checks the request against Fivetran and prints it, but sends nothing.
Add --apply to start the resync.

A resync is a one-time action, not a setting. Run this only from a manually started job, never
automatically on every merge.
"""
import argparse
import sys

import yaml

from fivetran_api import FivetranError, call, find_case_hint, get_tables, seg


def validate(config: dict):
    """Return (connection_id, scope) or raise ValueError with a plain message."""
    cid = str(config.get("connection_id", "")).strip()
    if not cid:
        raise ValueError("connection_id is missing.")
    scope = config.get("scope")
    if not isinstance(scope, dict) or not scope:
        raise ValueError("scope must list at least one schema.")
    for schema, tables in scope.items():
        if not isinstance(tables, list) or not tables or not all(isinstance(t, str) and t for t in tables):
            raise ValueError(f"scope.{schema} must be a non-empty list of table names.")
    return cid, scope


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="config/resync.yml")
    parser.add_argument("--apply", action="store_true", help="start the resync (default is dry run)")
    args = parser.parse_args(argv)

    with open(args.config) as f:
        config = yaml.safe_load(f) or {}
    try:
        cid, scope = validate(config)
    except ValueError as e:
        print(f"ERROR  {e}")
        return 1

    # Check every name against Fivetran first, so a typo fails here and not halfway through.
    try:
        current = get_tables(cid)
    except FivetranError as e:
        print(f"Could not read tables for {cid}: {e}")
        return 1
    problems = []
    for schema, tables in scope.items():
        for table in tables:
            if (schema, table) not in current:
                hint = find_case_hint(current, schema, table)
                msg = f"{schema}.{table}: not found in Fivetran."
                if hint:
                    msg += f" Did you mean {hint[0]}.{hint[1]}? Names are case-sensitive."
                problems.append(msg)
    if problems:
        for p in problems:
            print(f"ERROR  {p}")
        return 1

    total = sum(len(t) for t in scope.values())
    print(f"Connection {cid}: resync {total} table(s)")
    for schema, tables in scope.items():
        for table in tables:
            print(f"  {schema}.{table}")

    if not args.apply:
        print("\nDry run. Nothing was sent. Run with --apply to start the resync.")
        return 0

    try:
        call("POST", f"/connections/{seg(cid)}/resync", {"scope": scope},
             accept="application/json;version=2", context="resync")
    except FivetranError as e:
        print(f"\nFAILED: {e}")
        return 1
    print("\nResync started.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
