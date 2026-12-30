---
name: experiment-evidence
description: Run bounded research experiments and bind claims to evidence.
---
Use authorized resources and reviewed code. Archive commands, versions, data identities, seeds, timings, exit statuses, metrics and raw logs; keep simulated and synthetic tests distinct from real experiments. Retain errors and exclusions. Independently recompute key metrics and compare aligned baselines. Manifest and verify evidence; hashes establish integrity, not correctness.

Record execution, evidence integrity, protocol lock, baseline competence and scientific primary result separately. For a verified numeric summary, `python scripts/pilot_gate.py <record.json>` can distinguish execution failure/incompleteness, unverified evidence, a noninformative baseline, scientific rejection and eligibility for independent confirmation. The JSON requires execution, protocol_frozen, evidence_verified, competence (metric/observed/minimum/degenerate, or an explicit non-applicability reason), and primary (signed gain, minimum_gain, CI bounds, named boolean guardrails). Use the predeclared metrics and uncertainty unit, independently recomputed from actual raw evidence. The helper is a decision aid only; even a passing pilot is not a paper or proof of novelty. Do not run a primary evaluation after an unmet prerequisite merely to obtain a score.
