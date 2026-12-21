# Decision log

How an architecture decision record (ADR) is created. First draft. What a record is, when one is written and what it looks like: [`../adr/README.md`](../adr/README.md).

## Creating a record

1. **Recommend.** A planner may recommend a record while planning a change. The recommendation says how both conditions are met: the decision is architecturally significant, and its reasons lie outside the repository. A recommendation makes the plan wait for the maintainer.
2. **Decide.** The maintainer decides whether the record is written. No record is written automatically, and no kind of change requires one.
3. **Draft.** After the maintainer's yes, an agent drafts the record in `docs/adr/`. It takes the next free number, follows the format in the README, then runs:

   ```sh
   python3 pipeline/adr/adr.py index
   python3 pipeline/adr/adr.py check
   ```

4. **Approve.** The maintainer approves the record in the pull request review. `docs/adr/` is protected, so the record cannot merge without that approval.

## When two branches take the same number

`check` fails when a number is already used on `main` by another record. Give the newer record the next free number:

```sh
python3 pipeline/adr/adr.py renumber 0006-some-decision.md 7 --refs docs
```

It renames the file, changes its number and heading, changes `ADR-0006` references in the given files and folders, and rewrites the list.

## Using records

- A record explains a decision; it does not command. Binding rules live in `docs/architecture/` and `docs/guidelines/`.
- A task that conflicts with a record is raised with the maintainer, not built around.
- A hard-to-undo change needs the maintainer's approval in review, not a record.
