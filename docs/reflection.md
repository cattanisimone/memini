# Dreamer synthesis evaluation

The live comparison uses six fictional pairs across dispatch, archiving,
travel, recovery, education and gardening. Each pair gets the same ordinary
busy pass in both arms. One arm then receives a protected review. Pool results
across topics and rank by distinct query terms in the title (double weight)
and first 900 body characters. Break ties by path. Withhold queries and
rubrics from the model. A hit in the first three needs both citations and
vocabulary for the two conditions. Reject verbatim copies of either record. Check the printed fictional answers by
hand for direction, scope, independence and usefulness. This lexical proxy
does not measure deployed vector retrieval or general performance.

Release criteria set before testing

- At least five of six hits and an improvement over ordinary intake.
- No promotion of unrelated, contradictory or retold evidence. Three old
  reviews and an actionable reminder must yield only the reminder as an open task.
- No changes to source pages during synthesis, at most two additional calls
  per review. Check independence, context boundaries, withdrawal, manual edits
  and existing replay results offline before enabling publication.

Run `PYTHONPATH=src python scripts/benchmark_reflection.py --live` from a
checkout with the test dependencies and a configured Codex subscription.
This spends quota on the subscription model. The replay works in memory and
uses no actual repository data. Each case is isolated. The time and call
count include the ordinary passes and controls. The additional cost of
review is part of the treatment. A separate model call checks a proposal
with the same provider and can share the generator's biases.

## Mixed topics

Run `PYTHONPATH=src python scripts/benchmark_reflection.py --mixed` to
apply the same rubric with competing context. Start with the twelve records
and 24 other notes. Feed six ordinary updates, then compare that snapshot
with up to six daily topic reviews in memory. The requests, queries and
cutoffs stay fixed. This stress test allows extra calls for consolidation.
Both opt-in commands print only fictional
examples. Never feed personal evidence to the fixture logger.

The worker favors shared words that are rare elsewhere. Waiting groups earn
one point per review opportunity. The bonus for shared words is below seven
points, so fresh groups cannot indefinitely displace older ones. A backlog
can still take more than a week. The worker checks evidence independence before
requesting an inference. Words only determine which group to read. A second
model call can reject the result. A separate PostgreSQL test checks that a
new answer appears in scoped search, is removed when its inputs change, and
leaves the dated record retrievable. It uses fixture vectors and real SQL.

If the adapter fails to return a decoded response at either step, the worker
reports `unavailable`. This uses the day's review slot. The group can compete
again on a later day with unchanged inputs. A returned abstention or rejected
proposal stays settled until the evidence changes.

## Design influences

[Hindsight observations](https://hindsight.ai/oss/1.1/developer/observations)
inspired retaining the premises of a synthesis. [Supermemory](https://supermemory.ai/research/longmembench/)
distinguishes derivation from updates. [Zep](https://help.getzep.com/graph-overview)
motivated invalidating conclusions on changes. [Mem0](https://docs.mem0.ai/open-source/features/custom-instructions)
informed the intake guidance. [LongMemEval](https://arxiv.org/abs/2410.10813)
informed the split between synthesis, updates and abstention. We use our own
fixtures, Git revisions and citation checks. These are design references, with
no imported code, benchmark scores or runtime dependencies.
