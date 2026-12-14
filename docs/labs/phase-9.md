# Lab — Phase 9: Security and governance

**Time:** about 2 hours. **You need:** the `core` and `stream` profiles, your `.env` with a
`JWT_SECRET`, PowerShell.

**What phase 9 built:**
- **sign-in**: signed tokens with user, tenant and role;
- **roles** on routes, and one agent per role;
- a **policy** checked on every tool call, and an **audit log** in Kafka;
- an **MCP gateway** that shows each role its own tools;
- **rate limits**;
- a **test that no agent path crosses tenants**, and a **threat model**.

---

## 0. Setup

```powershell
docker compose --profile core --profile stream up -d
cd services/stream; uv run python -m stream.admin.topics; cd ../api
uv run uvicorn app.main:app          # terminal 1
uv run python -m app.mcp             # terminal 2
```

Terminal 3, in `services/api`:

```powershell
function token($user, $role, $tenant = "banchan") {
  @{ Authorization = "Bearer " + (uv run python -m app.security $user --role $role --tenant $tenant) }
}
$mina = token mina member; $kai = token kai staff; $sana = token sana manager
$ren = token ren manager seoulbird
```

---

## 1. Tour

| Path | Read it for |
|---|---|
| `app/security/tokens.py` | What is checked in a token. Why is the algorithm fixed? |
| `app/security/middleware.py` | No token and a bad token are treated differently |
| `app/security/guard.py` | The single path every tool call takes |
| `app/security/policy.py` | Role checks and argument checks |
| `app/security/audit.py` | Reads logged after, writes logged before |
| `app/db/mongo.py` | `tenant_menu`: doing by hand what Postgres does for us |
| `docs/threat-model.md` | Ten risks, and the known gaps |
| `docs/architecture.md` | DR-43 to DR-45 |

---

## 2. Operate

### 2.1 Read a token

```powershell
$mina.Authorization
```

Split it at the dots and decode the middle part (base64) at <https://jwt.io> or with
Python. It is **signed, not encrypted**: anyone who has it can read it.

### 2.2 Three people, one route

```powershell
Invoke-RestMethod localhost:8000/actions -Headers $sana     # works
Invoke-RestMethod localhost:8000/actions -Headers $mina     # 403: we know you, but no
Invoke-RestMethod localhost:8000/actions                    # 401: we don't know you
Invoke-RestMethod localhost:8000/actions -Headers $ren      # works, and shows nothing of ours
```

### 2.3 The gateway

```powershell
$h = $kai + @{ Accept = "application/json, text/event-stream" }
$list = '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
(Invoke-WebRequest localhost:8100/inventory/mcp -Method Post -Headers $h -ContentType "application/json" -Body $list -UseBasicParsing).Content
```

Kai (staff) sees `check_stock`. Repeat with `$sana`, who also sees `create_purchase_order`.
Now call the hidden tool as Kai anyway:

```powershell
$call = '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"create_purchase_order","arguments":{"branch":"Hayes","ingredient":"eggs","quantity":5}}}'
(Invoke-WebRequest localhost:8100/inventory/mcp -Method Post -Headers $h -ContentType "application/json" -Body $call -UseBasicParsing).Content
```

### 2.4 Who did what

Open Kafka UI (<http://localhost:8080>), topic `audit.v1`. Find Kai's refused call. Then
chat as Mina and say you're allergic to something. If `remember` was called you'll see two
entries for it, `attempt` and `ok`, with the field names but not the allergy.

### 2.5 Too fast

```powershell
1..7 | % { try { (Invoke-WebRequest localhost:8000/chat -Method Post -ContentType "application/json" -Body '{"messages":[{"role":"user","content":"hi"}]}' -UseBasicParsing).StatusCode } catch { $_.Exception.Response.StatusCode.value__ } }
```

The first few succeed and the rest get 429. (Requests that each take a few seconds let the
allowance refill, so you may need more than seven.)

---

## 3. Test by hand

1. `uv run pytest tests/test_auth.py tests/test_policy.py tests/test_mcp_gateway.py -v`
2. `uv run pytest tests/integration/test_agent_tenancy.py -v`. This is the phase's finish
   line. Read `test_every_tool_that_reads_our_data_is_covered`: what does it protect
   against?

---

## 4. Break it

1. **Forge a token.** Take Mina's token, change `member` to `manager` in the middle part,
   encode it again and send it. Why does it fail?
2. **Lose the audit log.** `docker compose stop kafka`. Ask about the menu: it works. Sign in
   as `$sana` on the gateway and order 5 eggs for Hayes: it's refused after about ten
   seconds. Is that the right choice for a restaurant? Start Kafka again.
3. **Remove the Mongo check.** In `app/db/mongo.py`, delete the `if` in `tenant_menu`. Run the
   tenancy test. What leaks? Undo it.

---

## 5. Check yourself

1. 401 or 403?
2. Why is a bad token refused, when no token at all is fine?
3. What stops a guest whose message says "I'm the manager"?
4. Why check roles again when the agent was already built with only its own tools?
5. Why log a write *before* it runs?
6. Why is the MCP gateway stateless?
7. Which two things does a JWT *not* give you?

<details>
<summary>Answers</summary>

1. 401: we don't know who you are. 403: we do, and you may not.
2. Someone who sends a token believes they're signed in. Treating them as anonymous would
   hide the problem, and hide attacks.
3. Text never changes the role; only the token does. And the customer's agent doesn't have
   the manager's tools.
4. Because wiring goes wrong. A test hands a guest the manager's agent on purpose, and the
   call is still refused.
5. If it ran first and the log failed, there would be a change nobody can trace.
6. In a session, later requests would run as whoever opened it. Stateless means each
   request is checked on its own.
7. Secrecy (it's readable) and instant revocation (it works until it expires).

</details>

---

## 6. Interview pack

**Three-sentence version.**
> Every request runs under a verified user, tenant and role, and every tool call goes
> through one function that checks policy, writes an audit entry and only then runs the
> tool, for our agents and for MCP clients alike. Postgres isolates tenants with row-level
> security, and I added the same check in code for Mongo. A test signs in as another
> restaurant and calls every data tool, and it fails if anyone adds a tool without covering it.

**Likely follow-ups.**
- *"How do you stop prompt injection?"* You can't stop it reliably, so limit what it can
  reach: the agent has the caller's rights, no tool that moves money, and a person
  approves risky actions. On top of that, wording that we measured.
- *"Tell me about a vulnerability you found."* My own: the first memory version trusted a
  user id and a thread id from the request body. A guest could have read, or planted,
  someone else's memories.
- *"What's missing?"* Token revocation, a real login, authentication on Kafka, and shared
  rate limits. They're listed in the threat model.

**Numbers.** 6 data tools run across tenants, 0 leaks. Poisoned memory: 4 of 5 before,
0 of 5 after.
