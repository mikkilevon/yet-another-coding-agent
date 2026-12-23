# Domain docs

How the engineering skills use this repo's domain documentation. The layout is single-context.

## Before exploring, read these

- `CONTEXT.md`: the words used in this project.
- `docs/adr/`: the ADRs that touch the area you are about to work in.

```
/
├── CONTEXT.md
├── docs/adr/
│   ├── 0001-commands-need-approval.md
│   └── 0002-worker-runs-inside-the-cli.md
├── src/harness/
└── evals/
```

## Use the glossary's vocabulary

When your output names a domain concept (an issue title, a refactor proposal, a test name), use the term as `CONTEXT.md` defines it. Do not use the synonyms it lists under _Avoid_.

If the concept is missing from the glossary, either you are inventing a word the project does not use, so reconsider, or there is a real gap, so note it for `/domain-modeling`.

## Flag ADR conflicts

If your output contradicts an ADR, say so instead of silently overriding it:

> _Contradicts ADR 0001 (commands need approval), but worth reopening because…_
