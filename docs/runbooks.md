# Runbooks

What to do when something breaks on the local cluster (`deploy/up.py`). Each one:
how you notice, how to confirm, how to fix.

`k` below stands for `kubectl --context kind-banchan`. In PowerShell:
`function k { kubectl --context kind-banchan @args }`

## First look, whatever the problem

```powershell
k get pods                                  # anything not Running and ready?
k logs deploy/api --tail 50                 # or indexer, memory, recall, aggregator
curl.exe -s localhost:8001/health           # which dependencies does the API see?
k get events --sort-by=.lastTimestamp | Select-Object -Last 20
```

## A new version is bad: go back

**Notice:** errors or wrong answers right after `deploy/up.py`.

```powershell
helm --kube-context kind-banchan history banchan
helm --kube-context kind-banchan rollback banchan <REVISION> --wait
```

Each run of `up.py` tags its images with the time, so the old revision still points at the
old code. **The database does not roll back.** Migrations must only add things, so that
the previous version keeps working on the new schema.

## The install stops at the setup job

**Notice:** `up.py` ends with `pre-install hooks failed`. The old version keeps running.

```powershell
k logs job/setup -c migrate      # then: seed-menu, topics, knowledge
```

- `migrate` fails: the SQL is wrong. Each migration is one transaction, so nothing is
  half-applied. Fix the file and run `up.py` again.
- `topics` fails: Kafka or the schema registry isn't ready, or a schema change is
  incompatible. The log says which.

## "Another operation is in progress"

**Notice:** `up.py` fails with `another operation (install/upgrade/rollback) is in progress`.
An earlier run was interrupted, and Helm still considers it running.

```powershell
helm --kube-context kind-banchan list --all --filter "data|banchan"     # pending-upgrade?
helm --kube-context kind-banchan rollback <data or banchan>             # to the last good one
```

Then run `up.py` again.

## The chat says it's over its rate limit

**Notice:** guests see "briefly over my rate limit"; `banchan_llm_calls_total` shows
`RateLimitError`.

1. `k logs deploy/api | Select-String "429"`: is the limit *per minute* or *per day*?
2. Per minute: wait. The chat already tries the two fallback models first.
3. Per day: that model is gone until the quota frees up. Answers keep coming from the
   fallbacks. **Check allergy answers by hand:** the safety evals were recorded with
   gpt-oss-120b only.

## A worker is falling behind

**Notice:** the `ConsumerLagGrowing` alert, or stale search results.

```powershell
k exec kafka-0 -- /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:19092 --describe --all-groups
k logs deploy/indexer --tail 50
```

- The same error again and again: one message can't be processed. Undecodable messages go
  to the topic's `.dlq` by themselves; anything else is a dependency that's down.
- No errors, but slow: usually the embedding API's limit.
- Restarting is always safe (`k rollout restart deploy/indexer`). Offsets are committed
  only after the work is saved, so nothing is lost and repeats change nothing.

## A food recall was missed

**Notice:** an alert on the FSA site that isn't in `GET /actions`.

1. Did the alert reach us? `k logs deploy/recall | Select-String "<alert id>"`
2. Not there: the hourly Airflow poll didn't publish it. Publish it yourself:
   `k exec deploy/recall -- python -m stream.ingest.fsa <alert id>`
3. There, but "not relevant": the matching was wrong. **Take the dishes off sale by hand
   first.** Then add the alert to `services/api/evals/recall/alerts.jsonl` with the right
   answer and fix the matching until the eval passes.

## An action was approved but nothing happened

**Notice:** `GET /actions` shows `approved`, and the dishes are still on sale.

The recall worker carries out decisions. `k get pods -l app=recall`, then its log. Once it
runs, it finds the decision and finishes it: don't approve again. To reverse a finished
action, use `python -m app.workflows.approve <id> undo --by <you>`.

## A guest asks to be forgotten

If they can sign in: `DELETE /memory/me` with their token. If they can't, issue a token
for their user id and call it for them. It removes facts, summaries and stored messages,
and blocks a replay from restoring them. Their messages leave Kafka within a day.
**Also delete their traces in LangSmith by hand**; we don't do that.

## A signing key leaked

Anyone holding `JWT_SECRET` can be any user of any tenant. Put a new value in `.env`
(`uv run python -c "import secrets; print(secrets.token_hex(32))"`), run `up.py`, and
everyone has to sign in again. Then read `audit.v1` for calls nobody recognises.

## Start again from nothing

```powershell
kind delete cluster --name banchan     # deletes the data too
uv run --no-project python deploy/up.py
```
