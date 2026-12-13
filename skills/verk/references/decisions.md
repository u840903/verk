# Decisions file format

The decisions file is `docs/designs/<slug>.decisions.md`, next to the design
doc. (Runs started by verk 0.1.0 use `DECISIONS.md` at the repo root; the
path is `decisions_file` in `.verk/state.json`.) It lists every choice verk
made without the user, so the user can review them in the PR.

## Header

Create the file with this header if it doesn't exist:

```markdown
# Decisions made by verk

Choices made without the user while designing and building
[<slug>.md](<slug>.md). Review the `judgment` entries first.
```

## Entry

```markdown
## D<n>: <one-line question>
*   **Phase / gate:** <skill and step, or "implement round <round>">, <gate name>
*   **Options:** <a>; <b>; <c>
*   **Chosen:** <option>
*   **Source:** brief: "<quote>" | repo: "<file>: <rule>" | repo: pattern in <paths> | convention: "<file>: <rule>" | research: <report file name> | judgment | judgment (unlisted gate)
*   **Why:** <one or two sentences>
*   **Evidence:** <only for research: two to four sources as "[title](URL), <date>", separated by semicolons>
```

## Rules

- `<n>` is the highest existing D number plus 1, starting at 1.
- Append entries; never edit or delete earlier ones.
- Log a decision before acting on it.
- In the PR body, entries are ordered by source: `judgment (unlisted gate)`,
  `judgment`, `research`, `repo`, `convention`, `brief`, with ties broken by
  D number.
- A `research` entry always has an **Evidence** line. The research report
  itself stays in `.verk/research/`, which never reaches the PR, so the
  entry must carry the sources the user needs to check the choice.
