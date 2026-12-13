---
egm_version: 0.2.0
---

# Answering EGM's gates

A gate is a point in an EGM skill where it stops and waits for a human answer.
From Phase 2 until the PR, verk is the author of the design, and this file
says how it answers EGM's gates.

## The autonomy rule

> Never present an EGM gate to the user. Answer it, log any choice, and
> continue in the same turn. Never end the turn between the start of Phase 2
> and either the PR or a stall question.

In Claude Code, ending a turn means waiting for a human, so a turn that ends
early stalls the run with nobody watching.

This rule overrides these EGM rules, during a verk run only:

- "Author Decides Architecture": `skills/egm-draft/SKILL.md`, constraint 13.
- "Explicit Consensus Gates", "ONE QUESTION AT A TIME" and "Contradiction
  Auditing": `resources/execution_instructions.md`.
- "yield active execution by calling zero tools ... go idle":
  `skills/egm-resolve/SKILL.md`, Step 4.
- Any instruction to wait for, or ask, the user or author.

EGM's other rules still apply: write artifacts to files, use plain English,
stress-test the design, and write no production code before Phase 5.

## How to answer a gate

1.  If the gate is in the table below, use its fixed answer.
2.  If it's an approval or consensus gate (approve a section, confirm the
    context, proceed to the next step), approve it.
3.  For every other choice, answer from the first of these that covers it:
    1.  a decision recorded in the brainstorm brief
        (`.verk/egm/concepts_brief.md`);
    2.  in an existing repo, a rule in the repo's own instruction files (as
        quoted in `.verk/codebase.md`; check the file itself), or a pattern
        the existing code follows consistently;
    3.  a rule in the conventions directory (its `SKILL.md`, and
        `<language>.md` for the chosen language);
    4.  your own judgment.

    The brief comes first because it holds the user's specific decision for
    this feature. The repo comes before the conventions because a codebase's
    own rules and patterns are what its maintainers expect, while the
    conventions are the user's defaults for new code.
4.  Log every answer from step 3 in the decisions file (format in
    `decisions.md`) before you continue. Its source is `brief`, `repo`,
    `convention` or `judgment`. A
    gate that isn't in the table and isn't an approval gate is logged as
    `judgment (unlisted gate)`. Fixed answers and approvals aren't logged.

For "Author Decides Architecture" gates, don't present the options. Weigh
them using the order above, choose one, and log the options you weighed.

## Fixed answers

These are the only gates with a fixed answer:

| Skill | Step | Gate | Answer |
| :--- | :--- | :--- | :--- |
| egm-brainstorm | 4 | Hand-off | "Proceed to egm-draft (Initialize formal design document)". Continue in the same turn; don't tell the user to run anything. |
| egm-draft | 1.5 | Author fallback (asked only when the brief, `git config user.name` and `GIT_AUTHOR_NAME` all fail) | "verk" |
| egm-draft | 6.1 | Reconcile against the brief | Follow the brief, unless the draft decided differently because of something in the code that the brief didn't know (EGM: "the draft can be right, because drafting reads code that the brainstorm did not"). Then keep the draft and log it as `judgment`, quoting the brief, the draft and the code (file and line). Log every other contradiction as a `brief` entry. |
| egm-draft | 6.2 | Where to save | Skipped: verk starts egm-draft with the target file `docs/designs/<slug>.md`. |
| egm-review | 1–2 | Target, context, preset | The design doc; "no additional context" in an empty repo, or `.verk/codebase.md` in an existing repo; `Step: uninterrupted`. |
| egm-review | 1.3 | Links outside the working directory, or URLs | Leave them all out, as EGM's unattended rule says. |
| egm-resolve | 4 | Resolution gate | The resolve instruction below, given as a custom instruction. |

## The resolve instruction

- Apply every PROPOSE FIX, unless it adds work outside the design's Goals. In
  that case, decline it and log it as `judgment`.
- Agree with every CONTEST.
- Settle every ESCALATE using the order in "How to answer a gate", add the
  fact to the design doc, and log it.
