"""Make Fivetran's table sync settings match config/sync-state.yml.

Default is a PLAN (reads from Fivetran, changes nothing). Add --apply to make the changes.
Exit code is 1 if anything in the config cannot be applied (unknown table, locked table,
failed call), so a pull request with a typo fails its check.

Tables not listed in the config are left untouched.
"""
import argparse
import sys

import yaml

from fivetran_api import FivetranError, call, find_case_hint, get_tables, seg


def label(value) -> str:
    return "on" if value is True else "off" if value is False else "unknown"


def build_plan(connection: dict, current: dict):
    """Compare desired vs current. Returns (changes, errors)."""
    changes, errors = [], []
    for schema, tables in (connection.get("schemas") or {}).items():
        for table, desired in (tables or {}).items():
            where = f"{schema}.{table}"
            if not isinstance(desired, bool):
                errors.append(f"{where}: value must be true or false, got {desired!r}")
                continue
            cfg = current.get((schema, table))
            if cfg is None:
                hint = find_case_hint(current, schema, table)
                msg = f"{where}: not found in Fivetran."
                if hint:
                    msg += f" Did you mean {hint[0]}.{hint[1]}? Names are case-sensitive."
                errors.append(msg)
                continue
            now = cfg.get("enabled")
            if now == desired:
                continue
            settings = cfg.get("enabled_patch_settings") or {}
            if settings.get("allowed") is False:
                reason = settings.get("reason_code") or settings.get("reason") or "not allowed"
                errors.append(f"{where}: cannot be changed ({reason}).")
                continue
            changes.append((schema, table, desired, now))
    return changes, errors


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="config/sync-state.yml")
    parser.add_argument("--apply", action="store_true", help="make the changes (default is plan only)")
    args = parser.parse_args(argv)

    with open(args.config) as f:
        config = yaml.safe_load(f) or {}
    connections = config.get("connections") or []
    if not connections:
        print(f"No connections listed in {args.config}.")
        return 1

    failed = False
    for conn in connections:
        cid = str(conn.get("id", "")).strip()
        name = conn.get("name") or cid
        if not cid:
            print("A connection entry has no id.")
            failed = True
            continue
        print(f"\n== {name} ({cid}) ==")
        try:
            current = get_tables(cid)
        except FivetranError as e:
            print(f"  Could not read tables: {e}")
            failed = True
            continue
        if not current:
            print("  Fivetran returned no tables for this connection. Nothing can be checked or changed.")
            failed = True
            continue

        changes, errors = build_plan(conn, current)
        for e in errors:
            print(f"  ERROR  {e}")
        if errors:
            failed = True
        if not changes:
            print("  No changes needed." if not errors else "  No applicable changes.")
            continue

        for schema, table, desired, now in changes:
            print(f"  {'APPLY' if args.apply else 'PLAN '}  {schema}.{table}: {label(now)} -> {label(desired)}")
            if not args.apply:
                continue
            try:
                call("PATCH", f"/connections/{seg(cid)}/schemas/{seg(schema)}/tables/{seg(table)}",
                     {"enabled": desired})
            except FivetranError as e:
                print(f"         FAILED: {e}")
                failed = True

    if not args.apply:
        print("\nPlan only. Nothing was changed. Run with --apply to make these changes.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
