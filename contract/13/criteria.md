1. `AGENTS.md` exists at the repository root and is non-empty.
2. `CLAUDE.md` exists at the repository root, and its whole content is the single line `@AGENTS.md`. A trailing newline is allowed. No other text, blank lines or headings.
3. `AGENTS.md` links to the vision at `docs/vision.md`.
4. `AGENTS.md` links to the system architecture at `docs/architecture/system.md`.
5. `AGENTS.md` links to the decision policy, which says when to write an ADR, at `docs/process/decision-log.md`.
6. `AGENTS.md` links to the ADR index at `docs/adr/README.md`.
7. Every Markdown link in `AGENTS.md` is relative to the repository root, so it has no URL scheme and no leading `/`. Each link resolves to an existing file or directory in the checkout.
8. Each link is a list item with a brief explanation of when the document is useful, meaning at least a few words of text besides the link itself.
9. `AGENTS.md` is compact: at most 30 lines, and it has no link beyond the four required documents.
10. The change is limited to adding `AGENTS.md` and `CLAUDE.md`. This is checked only indirectly: the four linked documents are unchanged in kind, so they still exist.

### Assumptions
- The decision policy is `docs/process/decision-log.md`. It holds the "When to write a record" section. The ADR index is the index in `docs/adr/README.md`.
- Links may carry `#anchor` fragments. The tests strip fragments before checking that the path exists.
- "Compact" is operationalised as 30 lines or fewer and exactly four links.

### Open questions
- Should `AGENTS.md` link to `docs/README.md` or to the ADR directory itself? The intent lists only four documents, so this contract allows only those four.
- Is a `CLAUDE.md` with no trailing newline acceptable? The tests accept both.