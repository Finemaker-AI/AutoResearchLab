# AutoResearchLab

[简体中文](README.zh-CN.md)
Agent-first, evidence-driven research with portable skills, a durable local experiment queue, and a simulated GPU scheduler. An existing coding agent (Codex, Claude Code, Gemini CLI, or another tool-enabled agent) can drive the workflow without using a new model API. The agent remains responsible for reviewing and running research code.

## Quick start
Clone the repository (git clone https://github.com/Finemaker-AI/AutoResearchLab.git), open it in your coding agent, and use Python 3.12 (tested). On Windows, install timezone data: `python -m pip install tzdata`.
```sh
python scripts/research.py init demo --question "Does the reviewed baseline improve held-out error?"
```
Ask the agent: **Read AGENTS.md and skills/index.md. Follow the research workflow for research/demo: freeze a falsifiable protocol, run actual measurements, retain negative results, and verify evidence.**
This works with a tool-enabled agent via files and shell; no provider-specific setup is required. It is not an unattended full research agent.

## Run the local CPU demonstration
```sh
python scripts/local_jobs.py --db runs/demo/jobs.sqlite enqueue demo --seed 11 --steps 45
python scripts/local_jobs.py --db runs/demo/jobs.sqlite work --owner local
python scripts/local_jobs.py --db runs/demo/jobs.sqlite status demo
```
Use `serve` instead of `work` for continuous polling. See `--help` for pause, resume and cooperative stop. The queue executes a fixed reviewed synthetic workload, not arbitrary commands. GPU planning (card type, VRAM, time windows, checkpoint accounting) is offline simulation only.

For research evidence, write outputs inside `research/demo/evidence/`, then:
```sh
python scripts/research.py manifest demo
python scripts/research.py verify demo
```
The manifest checks file integrity, not scientific validity. Projects, results, machine details and credentials remain local and ignored by Git.

## Tests
```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python scripts/verify_queue.py --out runs/check-queue
python scripts/verify_gpu_schedule.py --out runs/check-gpu
python scripts/verify_local_controller.py --out runs/check-controller
```
Use a fresh run folder. Examples are synthetic, not publishable results. The optional Codex CLI bridge in src/autoresearchlab/codex.py was previously tested for single-turn structured subscription requests; it requires a compatible CLI and login. The portable manual workflow does not require it.

## Skills and contributions
Start or resume each manuscript using [research-experience](skills/research-experience/SKILL.md), then follow [skills/index.md](skills/index.md) and [CONTRIBUTING.md](CONTRIBUTING.md). New skills are versioned Markdown files; never commit private research or copied unlicensed skills.

Developed around [AutoResearchClaw](https://github.com/aiming-lab/AutoResearchClaw), v0.5.0 baseline commit be4ba4755bf1b52220f25e13b2293b5956590070. This separate control layer does not vendor upstream or require it for quick start. The complete upstream pipeline, independent multi-agent review, real GPU training and automatic publication are not claimed. Licensed under [MIT](LICENSE); see [upstream attribution](NOTICE.md).

## Native skill discovery
Canonical skills live under `skills/`. The checked-in `.agents/skills/` and `.claude/skills/` are generated mirrors for clients that implement the documented project layouts: [Codex](https://learn.chatgpt.com/docs/build-skills), [Gemini CLI](https://geminicli.com/docs/cli/skills/), [VS Code Copilot](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference), and [Claude Code](https://code.claude.com/docs/en/skills). Open the clone as the project root. For other agents use AGENTS.md and skills/index.md directly. Layout and mirrors are tested; actual native discovery and invocation require the user's client and are not yet verified end-to-end for every agent. Update one source and run `python scripts/sync_skills.py`, then `python scripts/sync_skills.py --check` and commit both mirrors. Do not manually edit generated files.

## Figure quality and feedback loop
When a paper is being finalized, use `figure-review` to plan a main pipeline/conceptual overview, use the required architecture-diagram workflow and compare distinct layouts, obtain an honest independent visual review of final-size rendered pages, and redraw until the stricter main-pipeline and representative example visual-quality rubric is satisfied or an unresolved issue is reported. Initialize the private review record with `python scripts/figure_review.py init <slug>` and validate it with `python scripts/figure_review.py check <slug>`. This verifies recorded scores, blockers, artifact hashes and required fields, not aesthetics or genuine reviewer identity. A subjective gate requires actual visual inspection. Use `feedback-to-skill` to turn repeated user feedback into a general rule, tests and a repository commit; keep unpublished project details private.


New manuscripts require the independent blind reviewer/revision gate in docs/PEER_REVIEW_REVISION.md before submission packaging. Use actual isolated reviewers for novelty/method, evidence/reproducibility and writing/figures, separate AC synthesis and author responses, then exact revised-artifact recheck. Pending critical/major issues block clearance. Manuscript prose should convey scientific data, results, uncertainty and scope professionally, not internal process logs or gratuitous integrity self-evaluations; retain material failures, selection and limitations transparently. Do not auto-submit.

### Reviewer-driven readiness

New studies must lock and independently review the [evidence-readiness skill](skills/evidence-readiness/SKILL.md) before confirmatory outcomes, and bind actual results to final manuscript and supplement using docs/EVIDENCE_READINESS.md. This prospective evidence gate complements independent manuscript review and never substitutes for demonstrated science.

### Method name and seed reporting

Use [manuscript-reporting](skills/manuscript-reporting/SKILL.md) and docs/MANUSCRIPT_REPORTING.md for literature-checked method titles, consistent names and exact original code-arm mapping, all-predeclared-seed main summaries and complete per-seed supplementary records. Final reporting review binds to the exact package.
