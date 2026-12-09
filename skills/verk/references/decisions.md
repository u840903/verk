# DECISIONS.md format

`DECISIONS.md` lives at the target repo's root. It lists every choice verk
made without the user, so the user can review them in the PR.

## Header

Create the file with this header if it doesn't exist:

```markdown
# Decisions made by verk

Choices made without the user while designing and building
[docs/designs/<slug>.md](docs/designs/<slug>.md). Review the `judgment`
entries first.
```

## Entry

```markdown
## D<n>: <one-line question>
*   **Phase / gate:** <skill and step, or "implement round <round>">, <gate name>
*   **Options:** <a>; <b>; <c>
*   **Chosen:** <option>
*   **Source:** brief: "<quote>" | convention: "<file>: <rule>" | judgment | judgment (unlisted gate)
*   **Why:** <one or two sentences>
```

## Rules

- `<n>` is the highest existing D number plus 1, starting at 1.
- Append entries; never edit or delete earlier ones.
- Log a decision before acting on it.
- In the PR body, entries are ordered by source: `judgment (unlisted gate)`,
  `judgment`, `convention`, `brief`, with ties broken by D number.
