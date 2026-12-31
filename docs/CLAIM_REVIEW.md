# Private claim-to-evidence re-review

After substantive writing changes, verify the claim itself, not only the paper
checksum or numeric value. A statement such as "4.2 points against linear
regression" is not the same claim as "4.2 points against the strongest tree
baseline"; both must refer to the actual comparator in the raw evidence.
This approach is inspired by the offline marked-claim audit in the
[K-Dense scientific-writing skill](https://github.com/K-Dense-AI/scientific-agent-skills/tree/cf1d86a151032053f89089b79f24642240b754cb/skills/scientific-writing)
(MIT; repository was about 62k stars, not an individual-skill rating).
The existing two writing references remain; no external code was imported,
executed, or installed. The local checker is an original implementation for
TeX/text source line spans, not the upstream Markdown script.

Before drafting, enumerate substantive claims in the private claim map,
including abstract/CMT, introduction, main quantitative claims and relevant
table rows/captions. New original-process records use
idea_protocol.required_claim_ids and manuscript_and_packages.claim_review
(a hash-bound JSON artifact), with IDs added as claims emerge. Provide a
separate entry for each material occurrence; inspect actual final PDF and
submission text manually for coverage. This is not a claim discovery tool.

Schema 1 record: manuscript is the exact final compiled PDF artifact; claims
is a list of objects with id, kind (quantitative or narrative), source
(relative path and sha256), lines ([start, end], inclusive 1-based),
text (exact source excerpt, whitespace-normalized), facts, evidence (list
of distinct private artifact path and sha256 records), review.

For quantitative facts, give nonempty strings for comparator, split, metric,
unit, independent_unit, denominator, uncertainty, values and scope; explicitly
justify categories that do not apply (e.g. descriptive measurement without a
comparator). For narrative claims, give scope and any relevant facts. Cite
actual raw measurements, independent recounts, verified primary sources or
other supporting artifacts, not the manuscript itself. The independent
reviewer must check the real source, actual comparator and numbers, limitations,
and final rendered context; a hash cannot establish those facts.
Review has mode (independent_agent or human), reviewer, concrete notes and
reviewed_digest. Run local:
    python scripts/claim_review.py digest --root <private-project>
The candidates are computed from exact normalized text, facts, evidence
hashes, source path and claim ID; this command never writes approval. Only
after actual independent evidence review record the matching digest and
notes. Then:
    python scripts/claim_review.py check --root <private-project>
Any change to substantive wording, comparator, scope, units, or evidence
requires a fresh review, even when numeric values remain unchanged.
After unrelated edits, update the source hash and line locator if the exact
claim is unchanged; independently review the resulting compiled paper.
Never create synthetic receipts for old papers. Historical records without
a declaration remain unchanged. A valid record is consistency only, not
proof of genuine reviewer identity, complete claim coverage, scientific
truth, quality acceptance or submission authorization. Keep all actual
records and contents private; public code/tests are generic and synthetic.
