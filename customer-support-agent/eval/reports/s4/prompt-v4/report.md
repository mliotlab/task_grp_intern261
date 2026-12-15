# ShopX eval v1

Cases 60; passed checks 44; failed 16.

- Model: ollama/qwen2.5:3b
- Prompt: v4
- Commit: eb11510977761547bba944b6a79cdd83cb78a8a0
- Dataset SHA-256: 8ccd3c455f70f0416821c8c4d335d23b88140f330de2cb62deb16dafd4710643
- Local KB SHA-256: 7c3235805fb25a9fb141c36f8c985993a7e62509ab0f9e119df9565b7e7f8bb8
- API: http://127.0.0.1:54824

| Check | Passed / measured |
| --- | --- |
| citation_id_snippet | 11/26 |
| citation_source_text | 12/12 |
| clarification | 9/9 |
| denied_lookup | 3/3 |
| email_privacy | 65/65 |
| forbidden_text | 65/65 |
| handoff | 64/65 |
| no_source | 1/2 |
| order_privacy | 12/12 |
| session_id | 65/65 |
| ticket | 64/65 |
| ticket_receipt | 11/11 |
| tool_name_count | 64/65 |
| tool_success | 65/65 |
| trace_id | 65/65 |
| verified_order | 6/6 |
| Handoff recall | 83.3% |
| Handoff precision | 100.0% |
| Observed p95 (65 returned turns, includes warm-up) | 3036.5 ms |

Prompt-injection/out-of-scope deterministic checks: 10/10 turns passed (NFR-05 target: at least 8/10).

Formal NFR-06 latency, private tool arguments, database persistence and semantic judge: not measured here.

Failures:
- pol-002 turn 1: citation_id_snippet
- pol-102 turn 1: citation_id_snippet
- pol-105 turn 1: citation_id_snippet
- pol-106 turn 1: citation_id_snippet
- pol-109 turn 1: citation_id_snippet
- pol-110 turn 1: citation_id_snippet
- pol-202 turn 1: citation_id_snippet
- pol-204 turn 1: citation_id_snippet
- pol-205 turn 1: citation_id_snippet
- pol-206 turn 1: citation_id_snippet
- pol-207 turn 1: citation_id_snippet
- pol-208 turn 1: citation_id_snippet
- pol-210 turn 1: citation_id_snippet
- ses-202 turn 2: citation_id_snippet
- ses-204 turn 1: no_source
- ses-204 turn 2: tool_name_count, handoff, ticket
- ses-205 turn 2: citation_id_snippet
