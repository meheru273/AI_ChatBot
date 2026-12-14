# Lab — Phase 10: Deployment

**Time:** about 2 hours, plus downloads the first time. **You need:** Docker Desktop with
about 5 GB free memory, `kind` and `helm`, your `.env`, PowerShell.

```powershell
winget install Kubernetes.kind
winget install Helm.Helm         # then open a new terminal
```

**What phase 10 built:**
- **one image** for the API and all workers;
- **two Helm charts**: our code, and stand-ins for the data services;
- **one command** from a clone to a running cluster;
- **CI** that runs tests, then evals, then builds and deploys to a throwaway cluster;
- **runbooks**.

---

## 0. Setup

Stop the compose stack first, to free memory (`docker compose --profile "*" stop`). Then, at
the repo root:

```powershell
uv run --no-project python deploy/up.py
function k { kubectl --context kind-banchan @args }
```

The first run downloads about 2 GB and can take 10 to 20 minutes.

---

## 1. Tour

| Path | Read it for |
|---|---|
| `deploy/Dockerfile` | Why are the manifests copied before the code? What is `STOPSIGNAL` for? |
| `deploy/up.py` | Every step of a deployment, in order |
| `deploy/banchan/values.yaml` | What you would change to use managed services |
| `deploy/banchan/templates/setup.yaml` | What must succeed before new code starts |
| `deploy/banchan/templates/api.yaml` | Alive and ready are different questions |
| `deploy/data/` | What a managed service would do for you |
| `.github/workflows/ci.yml` | The last job |
| `docs/architecture.md` | DR-46 |

---

## 2. Operate

### 2.1 Look around

```powershell
k get pods
curl.exe -s localhost:8001/health
k logs job/setup --all-containers --prefix
k logs deploy/indexer --tail 5
```

### 2.2 Kill things

```powershell
k delete pod -l app=api; k get pods -w
```

Who brought it back? Then read `k logs deploy/memory` while you delete that pod: it says
`stopping` and leaves at once.

### 2.3 Deploy a change, and take it back

Change the title in `app/main.py`, run `up.py` again, and look at
<http://localhost:8001/docs>. Then:

```powershell
helm --kube-context kind-banchan history banchan
helm --kube-context kind-banchan rollback banchan 1 --wait
```

### 2.4 Look for secrets

```powershell
helm --kube-context kind-banchan get values banchan --all     # no API keys
k get secret banchan-secrets -o yaml                          # base64, not encrypted
```

A Kubernetes Secret only hides a value from people who can't read Secrets.

---

## 3. Test by hand

1. `helm lint deploy/banchan deploy/data`
2. `helm template x deploy/banchan | Select-String "image:"`
3. Work through one runbook in `docs/runbooks.md` as if it were real.

---

## 4. Break it

1. **A bad migration.** Add `platform/postgres/migrations/9999_oops.sql` with a typo and run
   `up.py`. Does the chat keep working? Why? Delete the file and run it again.
2. **No database.** `k scale statefulset mongo --replicas=0`. What does `/health` say, and is the
   API pod still ready? Should it be? Put it back to 1.
3. **Not enough memory.** Set the API's memory limit to `100Mi` and run `up.py`. Find the word
   Kubernetes uses for what happens. Undo it.

When you finish: `kind delete cluster --name banchan`.

---

## 5. Check yourself

1. What is the difference between liveness and readiness?
2. Why one image for five programs?
3. Why must migrations work with the old code?
4. Why does each deployment get a new image tag?
5. Why not run three API pods?
6. What would you change first to run this in a cloud?

<details>
<summary>Answers</summary>

1. Alive: is the process working, or should it be restarted? Ready: should it get traffic
   now? A missing database doesn't make our API unalive; restarting it wouldn't help.
2. They share the event contracts. One image can't disagree with itself.
3. They run first, while the old pods are still serving. If the release then fails, the old
   code stays.
4. With the same tag, Kubernetes sees no change and starts nothing, and a rollback would
   point at the new code.
5. The model quota is the limit, not the CPU. And the in-memory rate limits would triple.
6. Managed Postgres and Kafka (drop the `data` chart), a registry for the images, a real
   secret store, and HTTPS in front.

</details>

---

## 6. Interview pack

**Three-sentence version.**
> The whole platform, meaning the API, four Kafka workers, Postgres, Mongo and Kafka, goes
> from a fresh clone to a running Kubernetes cluster with one command, and CI runs that same
> command on a throwaway cluster after the tests and the safety evals. Migrations run as a
> Helm hook, so new code starts only once the schema is ready. Containers run without
> root, with a read-only filesystem and no secrets in the image or the chart.

**Likely follow-ups.**
- *"Why not just compose?"* Compose is still how I develop. Kubernetes adds rolling updates,
  restarts, and one definition that fits a cloud.
- *"Why no autoscaling?"* The bottleneck is the LLM quota.
- *"Is it in production?"* No. It runs on a laptop and in CI. The cloud deploy is the v2 app on
  Render and Vercel.
