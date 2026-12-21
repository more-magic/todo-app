# Decision log

## Why we keep decision records

We keep architecture decision records (ADRs) so we can judge whether a past decision still makes sense when circumstances change or new options emerge.

Each record describes the options we considered, what counted for and against each one, and why we chose one over the others. It captures the needs, constraints, assumptions and facts that mattered at the time and explains the trade-offs we accepted.

When we revisit a decision, we can see which of our original reasons still hold. We can then compare our choice with both the alternatives we set aside and any new options that have since become available.

## Who decides

The maintainer makes consequential or hard-to-reverse decisions. If the planner encounters an unresolved choice of this kind, it pauses the plan and raises the question with the maintainer. It describes the options and their consequences.

## When to write a record

During the interactive session where the maintainer makes the decision, the assistant may recommend a record if both conditions hold.

- The decision is architecturally significant.
- Important reasons lie outside the repository and would otherwise be lost.

The maintainer decides whether to write a record. A decision can require human approval without needing a record.

## Creating a record

With the maintainer’s agreement, the assistant drafts the record in the same session, while the research and reasoning are still available. It follows the [record format](../adr/README.md), takes the highest published number plus one, updates the index and checks the result.

```sh
python3 pipeline/adr/adr.py index
python3 pipeline/adr/adr.py check
```

The assistant opens a documentation pull request and links it from the issue when one exists. The maintainer reviews and approves the record before merge.

The open pull request serves as the proposal. Set `status` to `accepted` in the draft so the record takes effect on merge. If the maintainer declines, close the pull request without merging it. Use the date of the decision for `decided_on`.

## Maintaining records

When circumstances change or new options emerge, compare the options again using today's needs and facts. The maintainer decides whether to change the decision. The revisit checklist helps with this review and starts no work automatically.

Keep the original filename, number and decision date. Correct typos and broken links directly. For a change to the decision, add a dated note below the heading explaining what changed and why. Link to the issue or pull request where the maintainer agreed to the change.

- **Amendment.** If the change does not meet both conditions for a new record, amend the existing one. Keep the original reasons distinguishable from the later assessment.
- **Partial replacement.** Keep the record `accepted`. State which parts still apply and retain the context and alternatives needed to understand them. Before removing obsolete material, link to the last full version using a permanent link to the file at that commit.
- **Full replacement.** Set the old record to `superseded` and put the new record’s number in `superseded_by`.
- **Retirement.** When the decision no longer applies and has no successor record, set it to `retired` and leave `superseded_by` as `null`.

Create a replacement record only when it meets both conditions for a new record. Link the two records in both directions and say exactly what the new decision replaces.

For a fully superseded or retired record, keep the front matter, heading and dated note. Include a permanent link to the last full version in Git before removing the old sections. This keeps existing links working and the original evidence available. The index links directly to the successor so readers can skip the old file.

Update affected records together in one pull request. Regenerate the index, run the checks above and obtain the maintainer’s approval before merging.

## When two branches take the same number

Bring the latest records from `main` into the branch. Give only the unmerged record the next free number. Update its filename, number, heading and the references that point to it, then regenerate the index and run the checks. Leave published numbers and their references unchanged.

## Using records

A record explains why a decision was made. If a task conflicts with that decision, raise the conflict with the maintainer.
