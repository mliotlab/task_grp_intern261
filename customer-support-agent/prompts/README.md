# Prompts

Prompts are code: they are **versioned**, **reviewed in PRs** and **evaluated** before being promoted.

```text
prompts/
├── system/v1.md      # system prompt; {context} is replaced by retrieved chunks
└── tools/v1.json     # tool descriptions shown to the LLM
```

Workflow for a prompt change:

1. Copy `v1.md` → `v2.md` (never edit a version that has an eval report).
2. Run `PROMPT_VERSION=v2 make eval` and compare with the previous report.
3. Open a PR with both eval reports; record the change in [PROMPT_CARD.md](PROMPT_CARD.md)
   and [the Evaluation Report](../docs/EVAL_REPORT.md).
4. Promote by changing `PROMPT_VERSION` in `.env.example`.

For Sprint 4, v3 is the controlled baseline; v4 and v5 are experimental candidates.
Do not promote a candidate until semantic quality, privacy, handoff and release gates are met.
Follow the [AI handoff](../docs/SPRINT_4_AI_HANDOFF.md) for matched eval and trace comparisons.
