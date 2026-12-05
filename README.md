# Fivetran config as code

Two configuration files control Fivetran, each with its own GitHub Actions workflow.

| Config file | Purpose | Workflow | Trigger |
|---|---|---|---|
| `config/sync-state.yml` | Which tables sync (`true` = on, `false` = off) | `reconcile-sync.yml` | Pull request: read-only plan. Merge to `main`: apply |
| `config/resync.yml` | Tables to resync (historical reload) | `resync.yml` | Manual only (Actions tab > Run workflow) |

Tables not listed in `sync-state.yml` are left untouched. Names are case-sensitive.

## One-time setup

1. Put these files at the **root** of the repository (`.github/workflows/` must be at the root, on the default branch).
   If your default branch is not `main`, change `branches: [main]` in `reconcile-sync.yml`.
2. Create two environments (Settings > Environments): `fivetran-sync` and `fivetran-resync`.
   Add required reviewers where your GitHub plan allows, and limit both to the `main` branch.
3. Add the Fivetran **write** key as *environment secrets* in both environments:
   `FIVETRAN_API_KEY`, `FIVETRAN_API_SECRET`.
4. Add a **read-only** Fivetran key as *repository secrets*: `FIVETRAN_RO_API_KEY`, `FIVETRAN_RO_API_SECRET`.
   (Used by the pull request plan and the resync dry run.)
5. Protect `main` and require pull request review for changes under `config/`.
6. Replace `REPLACE_WITH_CONNECTION_ID` in both config files with your Fivetran connection ID.

## Everyday use

- **Enable or disable a table:** edit `config/sync-state.yml`, open a pull request, read the plan, get it reviewed, merge.
- **Resync tables:** edit `config/resync.yml` and merge it. Then Actions > "Resync tables" > Run workflow on `main`.
  Run once with "apply" unticked (dry run), then again with it ticked. Clear the file afterwards.

## Run locally

```
pip install -r requirements.txt
python -m unittest discover -s tests -v         # offline tests against a fake Fivetran server
export FIVETRAN_API_KEY=... FIVETRAN_API_SECRET=...
python scripts/reconcile_sync.py                # plan only
python scripts/reconcile_sync.py --apply        # make the changes
python scripts/resync.py                        # dry run
python scripts/resync.py --apply                # start the resync
```

## Known limits

- Tested only against a fake local server, not the real Fivetran API. Try a non-production connection first.
- The table PATCH sends `{"enabled": true/false}` only. Confirm Fivetran accepts it.
- Tables are read from `data.schemas` in Fivetran's response. If your connector differs, the scripts stop with an error.
- Table-level resync works only for connectors that support it.
