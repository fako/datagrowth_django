# LLM provider

Status: draft, 2026-12-23. The open questions below need answers before building starts.

One app, **`dgllmprovider`**, with two halves:

* **The provider side** is an OpenID Connect identity provider for Anthropic's Workload Identity Federation (WIF). It
  keeps track of accounts, decides whether an account may prompt right now, signs a short JWT, exchanges it at
  Anthropic for a short-lived access token and hands that token to the app that asked. It keeps a ledger of what each
  account (and each end user of an account) has spent and has left.
* **The Resource side** offers Datagrowth Resources that get a token from the provider through a `SessionResource`
  and prompt with it. When a prompt was sent, they report the token usage back so the provider can debit the ledger.

The Resource side depends on the provider side. The provider side doesn't know about the Resources.

**Code style.** Prefer longer methods that read as a procedure over many short functions. One-line helpers don't get
written. This plan only names methods that carry a real procedure.


## Why an identity provider

Anthropic now advises WIF over Developer API keys for servers. A workload shows a JWT signed by an identity provider
that Anthropic trusts, and gets back an access token (`sk-ant-oat01-...`) for one workspace. That token acts as a
service account and lives between 60 seconds and 24 hours. There is no long-lived key to leak or rotate.

Most workloads get their JWT from their platform (GitHub Actions, Kubernetes, a cloud). This project has no such
platform, so it becomes the identity provider itself: it holds a signing key and publishes the public half. That
fits well, because the provider wants to decide per request anyway whether an account may prompt.

Facts from the WIF docs that shape this plan:

* **Exchange:** `POST /v1/oauth/token` with `grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer`, `assertion`,
  `federation_rule_id` and `organization_id`. It returns `access_token`, `expires_in` and `scope`.
* **JWT requirements:**
  * an asymmetric algorithm (ES256 is fine; HMAC is refused) and a `kid` header that matches the published keys
  * `sub`, `iat` and `exp` claims, with a lifetime of at most 1 hour by default
  * a `jti` claim, which makes the JWT single-use
* **Issuer:** an issuer registers our signing keys in one of three ways:
  * `discovery` fetches `<issuer_url>/.well-known/openid-configuration` over public HTTPS on port 443
  * `explicit_url` fetches the JWKS from a URL we give
  * `inline` uploads the keys, and Anthropic never connects to us
* **Rule:** a rule binds the issuer to one Anthropic service account and one workspace. It does that through a
  `match` block (`subject_prefix`, `audience`, `claims`, or a CEL `condition`). It also sets the token's
  `oauth_scope` (`workspace:inference` or `workspace:developer`) and its `token_lifetime_seconds`, which runs from 60
  to 86400 and defaults to 3600.
* **Admin credentials:** issuers, rules and service accounts are created with an `org:admin` OAuth token, never with
  an API key. A rule with an `org:admin` scope can only be created in the Console.
* **Archiving:** archiving a rule stops new exchanges. The docs don't say whether tokens already issued stop working.
  Assume they run until they expire.
* **No spend cap per token:** an access token is a bearer credential for its whole lifetime. Anthropic has no spend
  cap per token or per service account.

The last point matters most for budgets. See "Budgets are enforced softly" below.


## Design choices

These answer the proposal. The open questions after this section are the ones still for your human to decide.

1. **The provider exchanges the JWT, not the app.** Apps ask the provider for a grant and get the Anthropic access
   token back. Apps never see a JWT, which is the thing that mints tokens. The provider writes down every grant, and
   the organization and rule IDs stay with the provider.

2. **A token belongs to an account, and is tracked per end user on our side.** Anthropic can't put an end-user UUID
   into a token. A grant is therefore issued for a pair (account, end user), and the provider keeps a grant row for
   it. The end user shows up at Anthropic in two ways:
   * the opaque UUID goes into `metadata.user_id` on every request
   * for accounts where end users get their own Anthropic user profile, the `anthropic-user-profile-id` header goes
     along too (open question 3)

   That is how "send over UUIDs and get differently tracked tokens" works.

3. **The kind of an account decides the rules on the provider side. The Resource classes only differ in what they
   send.** A client claiming to be a service account must not skip a budget check. The check has to happen where the
   grant is issued. The three Resource classes from the proposal stay as the names callers use, but they are thin.
   They share one session base class and one prompt class.

4. **Names.** The kinds are `service`, `community` and `user`, so they match `ServicePromptResource`,
   `CommunityPromptResource` and `UserPromptResource`. "Account" means our row. "Anthropic service account" means
   the `svac_...` at Anthropic.

5. **Budgets are enforced softly.** A grant is only issued while the balance is above a floor. Spend is debited after
   each prompt from the usage it reports. Tokens for community and user accounts live 5 minutes. Within one token's
   lifetime an app could overspend, so a balance can end up somewhat below zero. The next grant is then refused.
   Enforcing a hard limit would need a proxy in front of Anthropic that counts every request. That is out of scope
   here, and worth reconsidering if apps outside our control get community or user accounts.
   * **Backstop:** each kind gets its own Anthropic workspace, so its rate limits are separate and, where the
     organization has workspace spend limits, the Console caps a whole kind.

6. **Usage reports are trusted, and can be checked later.** Apps report token counts. The provider computes the cost
   itself from the model's prices in the Datagrowth registry, so apps can't report a price. Anthropic's usage and
   cost analytics API can later confirm the reports for each Anthropic service account, with a delay of 4 to 24
   hours. That reconciliation is a later step and not part of this plan.

7. **Each installation is its own issuer.** The hub and production each have:
   * their own signing key
   * their own `iss`, derived from `PUBLIC_URL`
   * their own Anthropic issuer and rules

   Production's key never reaches the hub. After a data sync the hub holds production's rule IDs. Exchanges against
   them fail safely, because `iss` doesn't match, but a `post_data` command set clears them anyway (see "Project
   wiring").


## Open questions

Each has a recommendation, marked (R).

1. **How many Anthropic service accounts?**
   * (R) One Anthropic service account and one rule for each of our accounts. Archiving the rule cuts that account
     off at Anthropic. Anthropic's analytics then show spend per account, which makes reconciliation possible. Each
     new account takes one provisioning step by your human (see "Provisioning at Anthropic").
   * Or one Anthropic service account per kind, so three rules in total. Provisioning happens once. Per-account
     tracking then exists only in our ledger.

2. **Which apps ask for grants?** Apps in this project, or other workspaces too, which reach us at
   `http://runtimes.workspaces:7000/r/datagrowth-django/web/`?
   * (R) Build the grant API with client authentication from the start, and use it for this project's own apps too,
     through the in-process `django_client` extractor. The Resource for other workspaces (`requests` extractor) is
     then a small subclass, built last.

3. **Do end users write prompt text themselves?**
   * If they do, Anthropic advises one user profile for each end user. A safety enforcement action then hits that
     person instead of the whole organization.
   * (R) Create a profile for each end user of `user` accounts, lazily on their first grant. For `community` accounts
     it depends on the answer. Start with `metadata.user_id` only if end users only pick from prompts the app wrote.

4. **Money.**
   * (R) The ledger counts in micro-dollars (integers, USD, the currency Anthropic bills in). Donations and purchases
     come in as credit entries that record the original amount and currency as details.
   * (R) In this plan, credits are added through the admin and through one service function. A payment provider
     (Mollie, Stripe) and its webhooks are a later plan. Which provider, and in which currency do people pay?

5. **A limit per end user on community budgets?** One person could empty the pot.
   * (R) An optional `daily_limit_per_end_user` on the account. Leave it empty for no limit.

6. **Stored responses on user accounts.** Prompt Resources load identical prompts from storage for free.
   * (R) Because `metadata.user_id` is part of the request body, and the body is part of the hash, each end user gets
     their own stored responses. Nobody gets another person's answer, and nobody gets one for free.
   * `ServicePromptResource` sends no end user, so service prompts keep sharing stored responses, as
     dgschemadiscovery does now.

7. **Token lifetimes.**
   * (R) 300 seconds for `community` and `user` rules, and 3600 for `service`. The rule sets the lifetime, so this is
     a provisioning value.

8. **How Anthropic gets our public keys.**
   * (R) `discovery` where the installation is reachable on public HTTPS at port 443. Rotation then needs no step at
     Anthropic.
   * `inline` otherwise, which needs a step at Anthropic for every rotation. The provisioning command supports both.

9. **dgschemadiscovery.**
   * (R) Once the provider works, move `SchemaDiscoveryPromptResource` onto `ProviderPromptResource` behind a
     `ServicePromptResource`, and remove `DATAGROWTH_ANTHROPIC_API_KEY`. That is a separate step after this plan.


## How a prompt gets a token

```
app                              dgllmprovider (provider side)                      Anthropic
UserPromptResource.extract(template, output, end_user=<uuid>)
 ├─ session step: ProviderGrantResource
 │    POST /dgllmprovider/grants ───► authenticate the client
 │    {account, end_user}             check: client may use account, account active,
 │                                    end user not blocked, balance above floor
 │                                    reuse a live token from memory, or:
 │                                      sign JWT (ES256, 60 s, jti = grant id) ─────► POST /v1/oauth/token
 │                                      ◄──────────────────────────────── access_token, expires_in
 │                                      create the user profile if needed ──────────► POST /v1/user_profiles
 │                                    write a TokenGrant row (never the token)
 │    ◄── {grant, access_token, expires_at, user_profile_id}
 ├─ main: ProviderPromptResource
 │    POST /v1/messages, Authorization: Bearer …, anthropic-user-profile-id: …,
 │    body metadata.user_id = <uuid> ──────────────────────────────────────────────► Messages API
 └─ when the response was not loaded from storage:
      POST /dgllmprovider/grants/<grant>/usage ───► cost from registry prices, debit the ledger
      {model, usage}
```


## Secrets

**My recommendation: environment variables, yes, but only for what is truly secret and only per installation.** The
reasoning goes per secret:

| Secret | Where it lives | Why |
|---|---|---|
| OIDC signing key (private, ES256, PEM) | `DGLLMPROVIDER_SIGNING_KEY` in the installation's `.env` | Anyone with this key can mint Anthropic tokens for every account. Not in the database: that gets copied to the hub on a data sync and ends up in backups. Not in `file_storages`, for the same reason. It can be regenerated, so it needs no backup |
| Previous signing key | `DGLLMPROVIDER_PREVIOUS_SIGNING_KEY`, optional | Only its public half is published, during a rotation. Nothing is signed with it |
| Anthropic `org:admin` credential | **Nowhere in the project.** Your human's admin shell (`ant auth login --profile admin --scope org:admin`) or the Console | Only needed to provision issuers, rules and service accounts. A runtime that never holds it can't escalate |
| Client secrets of apps that ask for grants | Database, hashed with Django's password hashers. Shown once when created | Like passwords. A hash that gets copied to the hub is useless there |
| This project's own client secret | `DGLLMPROVIDER_CLIENT_SECRET` | Lets this project's own apps use the same grant API as other workspaces |
| Anthropic access tokens | Process memory only | Never in the database, Redis, logs or stored Resources. They live 5 to 60 minutes |
| Organization ID | `DGLLMPROVIDER_ANTHROPIC_ORGANIZATION_ID` | Not secret, but it is a fact about the installation |
| Workspace, rule and service account IDs | On the account rows | Not secret. Cleared on the hub after a data sync |

Notes on environment variables:

* **Exposure:** they are in the `.env` file and in the environment of every process the workspace user runs. That is
  acceptable for a single-tenant home, as long as `.env` stays `0600` and settings never echo the key.
  * The setting's name contains `KEY`, so Django's debug page masks it.
  * The variable names avoid the `ANTHROPIC_` prefix, because the Anthropic SDKs and the `ant` CLI read those names
    themselves (`ANTHROPIC_IDENTITY_TOKEN`, `ANTHROPIC_ORGANIZATION_ID`, …).
* **A later step:** signing is one function, so moving the key into a KMS or HSM that signs without handing the key
  out stays a contained change.
* **Rotation:**
  1. Generate a new key.
  2. Move the current key to `…_PREVIOUS_…` and put the new key in `…_SIGNING_KEY`. Both public halves are now
     published.
  3. With `inline`, upload the new keys at Anthropic.
  4. Wait 15 minutes before tokens get signed with the new key, which is Anthropic's advice for caching. Because
     JWTs only live 60 seconds, signing can switch right after that.
  5. Remove the previous key a few minutes later.

  `generate_signing_key` prints a new key in the format of the variable.
* **An empty key disables the provider.** `configure` may leave it empty. Then the discovery and JWKS endpoints
  return 404, grants return 503, and the rest of the project runs normally.


## Part 1: the provider side

### Models (`dgllmprovider/models.py`)

```python
class AccountKind(models.TextChoices):
    SERVICE = "service"
    COMMUNITY = "community"
    USER = "user"


class Account(models.Model):
    slug = models.SlugField(unique=True)                      # also the JWT subject: "account:<slug>"
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=16, choices=AccountKind.choices)
    is_active = models.BooleanField(default=True)            # "turning a service account off is done in the database"
    balance_floor = models.BigIntegerField(default=0)        # micro-dollars a balance must exceed for a grant
    daily_limit_per_end_user = models.BigIntegerField(null=True, blank=True)   # open question 5
    # per installation, filled by dgllmprovider_federation --link, cleared on the hub after a data sync
    anthropic_service_account_id = models.CharField(max_length=64, blank=True)
    anthropic_federation_rule_id = models.CharField(max_length=64, blank=True)
    anthropic_workspace_id = models.CharField(max_length=64, blank=True)
    created_at, updated_at


class Client(models.Model):                                  # an app that may ask for grants
    slug = models.SlugField(unique=True)
    secret_hash = models.CharField(max_length=255)           # django.contrib.auth.hashers.make_password
    accounts = models.ManyToManyField(Account, related_name="clients")
    is_active = models.BooleanField(default=True)
    created_at


class EndUser(models.Model):
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="end_users")
    uuid = models.UUIDField()                                # the app's opaque id for the person
    anthropic_user_profile_id = models.CharField(max_length=64, blank=True)   # "uprof_...", open question 3
    is_blocked = models.BooleanField(default=False)
    created_at

    class Meta:
        constraints = [UniqueConstraint(fields=["account", "uuid"], name="enduser_unique_uuid")]


class TokenGrant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)   # also the JWT's jti
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="grants")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="grants")
    end_user = models.ForeignKey(EndUser, null=True, on_delete=models.PROTECT, related_name="grants")
    scope = models.CharField(max_length=64)
    issued_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    # the access token itself is never stored


class LedgerEntry(models.Model):                             # append-only, the only source of balances
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="ledger")
    end_user = models.ForeignKey(EndUser, null=True, on_delete=models.PROTECT, related_name="ledger")
    grant = models.ForeignKey(TokenGrant, null=True, on_delete=models.PROTECT, related_name="ledger")
    amount = models.BigIntegerField()                        # micro-dollars, credits positive, debits negative
    source = models.CharField(max_length=32, choices=LedgerSource.choices)   # donation, purchase, usage, refund, manual
    reference = models.CharField(max_length=255, blank=True) # payment id or the like
    details = models.JSONField(default=dict)                 # model and token counts, original amount and currency
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [UniqueConstraint(fields=["source", "reference"], condition=~Q(reference=""),
                                        name="ledgerentry_unique_reference")]   # retried payment webhooks credit once
```

* **What a balance is** depends on the kind:
  * `community`: the sum of all entries of the account. Debits still carry the end user, so the admin shows who
    spent the pot.
  * `user`: the sum of the entries of that end user.
  * `service`: has no balance. Usage is still written as debits, for the record.
* **Concurrency:** balances are summed under `select_for_update()` on the account row (community) or the end-user row
  (user), both when a grant is checked and when usage is debited. Add a balance column only if the sum ever gets slow.
* **Admin:**
  * `Account`: shows balances and is linked to the ledger, with actions to deactivate.
  * `EndUser`: shows balances, with actions to block.
  * `Client`: creating one shows the secret once.
  * `TokenGrant` and `LedgerEntry`: read-only. An admin "add credit" action writes a `manual` entry.

### Signing and discovery (`dgllmprovider/signing.py`, `dgllmprovider/api.py`)

* **Settings:**
  * `DGLLMPROVIDER_SIGNING_KEY` and `DGLLMPROVIDER_PREVIOUS_SIGNING_KEY` are read once at startup.
  * The `kid` of a key is its RFC 7638 thumbprint, so it never has to be configured.
  * `DGLLMPROVIDER_ISSUER` is `PUBLIC_URL + "/dgllmprovider"`, or empty without a `PUBLIC_URL`, which disables the
    provider just like an empty key does.
* **`sign_assertion(account, grant) -> str`:** ES256 with these claims:

  | Claim | Value |
  |---|---|
  | `iss` | the issuer |
  | `sub` | `account:<slug>` |
  | `aud` | `https://api.anthropic.com`, which the rule matches as `audience` |
  | `iat`, `exp` | now, and now + 60 s |
  | `jti` | the grant id |
  | `dg_kind` | the account's kind, matched by the rule as defense in depth |

  The end user's UUID stays out of the JWT. Anthropic doesn't need it there.
* **Endpoints:** a Ninja API mounted at `dgllmprovider/`:
  * `GET /dgllmprovider/.well-known/openid-configuration` returns `issuer`, `jwks_uri`,
    `id_token_signing_alg_values_supported: ["ES256"]` and `subject_types_supported`.
  * `GET /dgllmprovider/jwks.json` returns the public halves of the current and previous keys.
  * Both are public and cacheable for a few minutes.
* **Library:** PyJWT with `cryptography` (which is already a dependency) for signing and for JWK export.

### Grants (`dgllmprovider/services.py` and the API)

`issue_grant(client, account_slug, end_user_uuid) -> GrantResult` is the procedure behind the endpoint. It runs in
this order:

1. **Look up the account.** It has to exist, `is_active`, and be linked to Anthropic (a rule ID is present). The
   client has to be active and allowed for the account.
2. **Check the end user.**
   * `service`: an end user is optional. If one is given, it is recorded but doesn't change anything.
   * `community`: optional.
   * `user`: required.

   A blocked end user is refused. The `EndUser` row is created on first sight.
3. **Check the balance** under a row lock. Kinds other than `service` need a balance above `balance_floor`.
   `daily_limit_per_end_user` is checked against the debits of the end user since 00:00 UTC.
4. **Reuse a token** from the process-local cache keyed by (account, end user), when it still has more than 60 seconds
   left. The cache is a dict in the module, so every uvicorn worker has its own. That's fine: it just means one
   exchange per worker.
5. **Otherwise exchange:**
   1. create the `TokenGrant` id
   2. sign the assertion
   3. `POST https://api.anthropic.com/v1/oauth/token` with `requests`, with the account's rule ID, the organization ID
      and the workspace ID
   4. store the `TokenGrant` row with `expires_at` from `expires_in`
   5. put the token in the cache

   A 401 from Anthropic is opaque on purpose ("Authentication failed"). The error says to look at the authentication
   history in the Console.
6. **For `user` accounts (open question 3), create the user profile** if the end user has none:
   * `POST /v1/user_profiles` with the account's own token. This needs a rule with scope `workspace:developer`, so
     `user` rules get that scope and the other kinds get `workspace:inference`.
   * The create isn't idempotent, so it happens under the end user's row lock, with retries turned off, and the
     `uprof_...` is saved right away.
   * Send `external_user_details.reference_id` = the end user's UUID, and keep the default `access_type`
     (`application`).
7. **Return** the grant id, the access token, `expires_at` and the user profile id.

The endpoints:

* **`POST /dgllmprovider/grants`**
  * Clients authenticate with `Authorization: Bearer <client slug>:<secret>`, checked with `check_password`.
  * Body: `{"account": "<slug>", "end_user": "<uuid>" | null}`.
  * Answers, as JSON:
    * 200 with the grant
    * 401 for a bad client
    * 403 for a client that isn't allowed, an inactive account or a blocked end user
    * 402 when the balance is too low or the daily limit is reached
    * 503 when the provider is disabled or the account isn't linked
    * 502 when the exchange at Anthropic fails
  * Responses carry `Cache-Control: no-store`.
* **`POST /dgllmprovider/grants/<grant>/usage`**
  * Body: `{"model": "<registry llm tag>", "usage": {...}, "request_id": "..."}`.
  * Only the client that got the grant may report. Usage may arrive after the grant expired, up to an hour.
  * The cost comes from `DATAGROWTH_REGISTRY.get_llm(model).costs`:
    * input and output tokens at their prices
    * cache reads at the cache price
    * cache writes at 1.25 × the input price, because the registry has no price for them
  * Writes one `usage` debit with the token counts in `details`. A repeated `request_id` is ignored.
* **`GET /dgllmprovider/accounts/<slug>/balance?end_user=<uuid>`** lets apps show a balance. Same client
  authentication.

### Provisioning at Anthropic

The project holds no admin credential, so your human provisions by hand. Commands do the bookkeeping:

* **`python manage.py generate_signing_key`** prints a new ES256 key in the format of `DGLLMPROVIDER_SIGNING_KEY`.
* **`python manage.py dgllmprovider_federation --issuer [--inline]`** prints the issuer to register. With `--inline`
  it prints the public keys in the `jwks.keys` format. It prints both YAML for `ant organization:federation:issuers
  create` and the values for the Console.
* **`python manage.py dgllmprovider_federation <account-slug>`** prints the Anthropic service account and the rule to
  create:
  * the service account gets `organization_role: developer`
  * the rule matches on `subject_prefix: account:<slug>` (exact, no `*`), `audience` and
    `claims: {dg_kind: <kind>}`
  * it uses the workspace of the account's kind, the scope from step 6 and the lifetime from open question 7
* **`python manage.py dgllmprovider_federation <account-slug> --link --rule fdrl_… --service-account svac_…
  --workspace wrkspc_…`** stores the IDs on the account.
* **`python manage.py dgllmprovider_check <account-slug> [--end-user UUID]`** gets a grant and sends one tiny Haiku
  prompt through `ServicePromptResource` (or the class matching the kind). It costs a fraction of a cent, so your
  human runs it by hand.

Your human runs the `ant` commands in a dedicated admin shell (`ant auth login --profile admin --scope org:admin`),
or uses the Console's Workload identity page. Do this once per account and installation, and once per installation
for the issuer and the three workspaces.


## Part 2: the Resources (`dgllmprovider/resources.py`)

### `ProviderPromptResource(AnthropicPromptResource)`, the main

* **`auth_headers()` returns `{}`.** The session adds the token, so the `api_key` configuration isn't needed.
  `AnthropicPromptResource.auth_headers` raises without one.
* **Inputs:** `ProviderPromptInputs(PromptInputsValidator)` adds `end_user: UUID | None = None`.
* **`data()`:** calls super and adds `"metadata": {"user_id": str(end_user)}` when an end user is set. That gives the
  per-end-user hashing from open question 6.
* **Defaults:** `STORAGE` stays `DjangoStorage`, so the project decides which table stores responses, as with
  dgschemadiscovery. `llm` gets a default, the same workaround `SchemaDiscoveryPromptResource` needs (see
  `datagrowth/version.py`).
* **Subclassing:** project prompt Resources subclass this class instead of `AnthropicPromptResource`.

### `ProviderGrantResource(HttpResource)`, the session step

* `EXTRACTOR` is `django_client`, and `HEADERS = {"Host": "127.0.0.1"}`, as `ChaosdataResource` does. It sends
  `POST /dgllmprovider/grants/`.
* **Auth:** `auth_headers()` reads the client slug and secret from the Datagrowth configuration namespace
  `dgllmprovider`, which `web/settings.py` fills from `DGLLMPROVIDER_CLIENT_SECRET`.
* **No `STORAGE`**, so the response that holds the token is never written. `purge_at` is `expires_at` minus 60
  seconds, which is what makes `ResourceStepCompleted.expire_at` right.
* **A failed grant is unsuccessful:** a 402, 403 or 503 makes the Resource unsuccessful, so the `SessionResource`
  raises and the caller can tell "no budget" from "Anthropic failed" by the status.

### `ProviderSessionResource(SessionResource[ProviderPromptResource])`, the shared base

```python
class ProviderSessionResource(SessionResource[ProviderPromptResource]):
    SESSION_STEPS = [ResourceStep(name="grant", resource=ProviderGrantResource)]
    END_USER_REQUIRED: ClassVar[bool] = False
    END_USER_ALLOWED: ClassVar[bool] = True
```

* **`prepare_session_step_inputs`** passes the account (from configuration) and `end_user` (from the prompt inputs)
  to the grant step. It also enforces `END_USER_REQUIRED` and `END_USER_ALLOWED` early, with a clear error.
* **`grant_update_session(resource, session)`** fills the session:
  * `session.headers`: `Authorization: Bearer …` and, when there is one, `anthropic-user-profile-id`
  * `session.parameters`: `grant`
  * `session.expire_at`: `expires_at` minus 60 seconds
  * `session.is_ready`
* **`prepare_main_signature`** sets `signature.auth = HttpAuth(headers=session.headers)`. `HttpAuth` is excluded from
  the hash and from serialization, so neither the token nor the profile ID reaches stored responses.
* **`extract_main` is overridden.** It calls super, then reports usage with a second small `ProviderUsageResource`
  (also `django_client`, also without storage). It only reports when the main was successful and wasn't loaded from
  storage. Check in the implementation how to tell those apart (dgschemadiscovery already counts
  `prompts_from_storage`). A failed report is logged, not raised: the prompt already succeeded.
* **No `STORAGE` on the session Resource itself.** `DjangoStorage` doesn't save `session` or `main` anyway, so the
  token couldn't leak there. Restoring a session from storage isn't useful for tokens that live 5 minutes.

### The three classes callers use

```python
class ServicePromptResource(ProviderSessionResource):
    END_USER_ALLOWED = False          # shares stored responses, like dgschemadiscovery

class CommunityPromptResource(ProviderSessionResource):
    END_USER_REQUIRED = False         # optional, recorded for tracking and the daily limit

class UserPromptResource(ProviderSessionResource):
    END_USER_REQUIRED = True
```

Use:

```python
resource = UserPromptResource(config=config, main=MyPromptResource(config=config))
resource = resource.extract("answer.json.tpl", Answer, context={...}, end_user=person_uuid)
```

`config` names the account (`dgllmprovider.account`). Which kind the account is gets checked by the provider, not by
the class.

### `RemoteProviderGrantResource` and `RemoteProviderUsageResource` (last, open question 2)

These are subclasses with the `requests` extractor and a configured `provider_url`. Other workspaces use them with a
`Client` secret of their own.


## Project wiring

* **Settings:**
  * `INSTALLED_APPS` gets `dgllmprovider.apps.DgllmproviderConfig`, and `web/urls.py` mounts the API at
    `dgllmprovider/`.
  * `web/settings.py` reads the variables below. An empty key or a missing `PUBLIC_URL` disables the provider.
* **`pyproject.toml`:** add `PyJWT` and `dgllmprovider*` to `packages.find`. Ask your human to run
  `invoke runtimes.install`.
* **`workspace.json`:**
  * `environment` gets `DGLLMPROVIDER_SIGNING_KEY`, `DGLLMPROVIDER_PREVIOUS_SIGNING_KEY`,
    `DGLLMPROVIDER_CLIENT_SECRET` and `DGLLMPROVIDER_ANTHROPIC_ORGANIZATION_ID`. All may be empty.
  * A command set `dgllmprovider_unlink` runs `python manage.py dgllmprovider_unlink`. That command clears the
    Anthropic IDs on accounts, clears user profile IDs on end users, and re-hashes this project's own `Client`
    secret from `DGLLMPROVIDER_CLIENT_SECRET`. It goes in `post_data` after `migration`, so the hub never sends test
    traffic with production's profile IDs, which Anthropic's docs warn against.
  * No new runtimes.
* **Migrations** only add tables, so the existing `migration` command set can run before or after the restart.


## Tests

All tests run without Anthropic. A fake replaces the token exchange and the user profile create, recording the
assertions it got.

* **Signing:** the assertion verifies against the published JWKS. It also checks:
  * the claims and the `kid` thumbprint
  * that the previous key is published but never used to sign
  * that an empty key disables the endpoints
* **Grants:**
  * every refusal: bad client, client not allowed, inactive account, unlinked account, blocked end user, `user`
    account without an end user, balance at or below the floor, daily limit reached
  * token reuse from the cache and a new exchange near expiry
  * user profiles are created once, also when two grants race
  * no response or row contains the token, except the grant response itself
* **Ledger:**
  * the cost computed from registry prices, cache writes included
  * duplicate `request_id`s and duplicate payment references are ignored
  * balances per kind
  * a balance may go below zero after a grant, and the next grant is refused
* **Resources:** a `UserPromptResource` against the grant API with the exchange faked, and the scripted fake prompt
  Resource from `dgschemadiscovery/tests/fakes.py`. The tests check that:
  * the session carries the bearer header into `HttpAuth` and not into the stored signature
  * `metadata.user_id` changes the hash
  * usage is reported once for a fresh response and not for a stored one
  * `ServicePromptResource` refuses an end user
* **Admin:** list, detail and the add-credit action.


## Order of work

1. App, dependency, settings that read the variables, and `generate_signing_key`.
2. Models and admin, with tests.
3. Signing, discovery and JWKS, with tests.
4. `issue_grant`, the grant, usage and balance endpoints, and the faked exchange, with tests.
5. `dgllmprovider_federation` and `dgllmprovider_unlink`, plus `workspace.json`.
6. **Your human:**
   * generates the key and runs `invoke workspace.configure`
   * creates the three workspaces and the issuer
   * provisions one `service` account, and runs `dgllmprovider_check` by hand
7. `ProviderPromptResource`, `ProviderGrantResource`, `ProviderSessionResource` and the three classes, with tests.
8. User profiles for `user` accounts, then a manual `dgllmprovider_check` with an end user.
9. The remote Resources for other workspaces, if open question 2 says so.
10. Later plans: moving dgschemadiscovery over (open question 9), payments (open question 4), and reconciliation
    with Anthropic's usage and cost analytics.


## Risks

* **Overspending within a token's lifetime.** Enforcement is soft (design choice 5). Short lifetimes, the floor and
  workspace spend limits keep the gap small. Apps outside our control would need the proxy.
* **Reports that don't come.** An app that crashes after the prompt and before the report spends without a debit.
  Reconciliation against Anthropic's analytics catches this later, per Anthropic service account (open question 1).
* **Price estimates.** The registry doesn't model Haiku's five-times price above 100K input tokens, or the exact price
  of cache writes. The ledger is an estimate, and invoices are the truth.
* **The signing key is the crown jewel.** Anyone who has it can mint tokens for every linked account until the key is
  rotated. Rules match the exact subject and `dg_kind`, so a key can't reach Anthropic service accounts that aren't
  linked here. The key stays out of the database, backups and the hub.
* **Domain changes.** `iss` is derived from `PUBLIC_URL`. If an installation's name changes, its issuer has to be
  registered again at Anthropic, or every exchange fails with an opaque 401.
* **A slow first prompt.** A grant adds one in-process request, plus one exchange at Anthropic when no live token is
  cached. Later prompts in the token's lifetime only pay the in-process request.
