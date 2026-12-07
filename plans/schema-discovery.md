# Schema discovery

Status: built, 2026-12-06. See "Implementation notes" at the end for where the build differs from this plan.

Two apps:

* **`chaosdata`** is a test bed and the place for concrete runs. It loads datasets of loosely structured JSON
  documents, serves them over paginated endpoints and offers a `ChaosdataResource` that walks those pages. It decides
  where the LLM responses of its runs get stored, and it runs discovery against the real LLM.
* **`dgschemadiscovery`** is the product. Its `SchemaDiscovery` processor reads documents from any Resource through a
  `TransformProcessor` and asks Haiku 5.5 to grow a JSON Schema, one anomaly at a time. Every change is stored as a
  `DatasetSchemaVersion`. It owns the Haiku prompt Resource and the prompts. It doesn't know about concrete runs: it
  has no storage table for LLM responses, no snapshots or recordings, and no live tests.

This is the same border as between `workflows` and `dghumanloop`: the app with the concrete runs owns the live
end-to-end tests, and the product app is tested with fakes.


## Decisions

These were open questions, answered on 2026-12-06. The rest of the plan refers to them by number.

1. **Schemas stay strict.** Every object stays closed (`"additionalProperties": false`). A candidate that leaves an
   object open, or that is `true` or `{}`, counts as a failed round in step 5.

2. **New versions only widen the schema.** Properties added after they were first seen are never `required`, and
   types are never narrowed. The prompt states this rule. Each candidate is also validated against an in-memory
   sample of the last 50 documents that passed, and a failing sample document goes to the reconcile prompt together
   with the failing anomalies.

3. **After 3 failed reconcile rounds the document is skipped.** The current schema stays, the document is stored as a
   `DatasetSchemaRejection` with the last candidate and its errors, and the run continues. The report lists the
   rejections.

4. **A `DatasetSchema` is identified by an explicit name** in the processor config, for example
   `schema="chaosdata:<slug>"`. A rerun continues from the latest version of that name. `--reset` on the command
   deletes the existing versions first.

5. **`ChaosdataResource` uses the in-process `django_client` extractor.** It sends `Host: 127.0.0.1`, because the test
   client's default `testserver` isn't in `ALLOWED_HOSTS` outside the test runner.

6. **The chaosdata endpoints return JSON only**, through Django Ninja. People browse the data in the admin.

7. **The test data is real.** Two archives sit in the home folder and stay out of git:

   | Archive | Documents | Typical document |
   |---|---|---|
   | `zi-functies.tar.xz` | 455 | 40–65 KB: `detail`, `related` (lists of objects), `followup`, `education`, `crawled_at` |
   | `zi-opleidingen.tar.xz` | 5,582 | 10–25 KB: one `opleiding` object with nested `competentieClusters` |

   Both are flat archives of `<id>.json` files. Unit tests don't use them: they build small archives in memory and
   create documents through the ORM. Only the end-to-end test uses them.

8. **Concrete runs belong to chaosdata.**
   * dgschemadiscovery defines `SchemaDiscoveryPromptResource` (Haiku 5.5) and its prompt templates, and uses that
     Resource by default.
   * It doesn't decide where responses are stored, and it records no snapshots. The prompt Resource uses
     `DjangoStorage`, and the project that runs discovery lists it in a storage model of its own. Here that is
     chaosdata's.
   * Credentials come from Datagrowth configuration, as for every vendor Resource. Neither app manages them.
   * dgschemadiscovery's tests never call the LLM. They check the requests the prompt Resource would send, and they
     run the discovery loop against a scripted fake prompt Resource, the way `dghumanloop/tests/fakes.py` fakes its
     Resources.
   * chaosdata runs the real tests through `discover_chaosdata_schema`, the way `workflows/tests/test_e2e.py` tests
     `dghumanloop`.
   * No pytest is needed: `jsonschema` is the only new dependency.

9. **Haiku runs at effort `high` for now.** Once runs at `high` work, try `low` to compare.

10. **Your human runs the end-to-end test.** Its assertions get decided after the first runs. Until then it reports
    what happened and only fails on exceptions.

**Code style.** Prefer longer methods that read as a procedure over many short functions. One-line helpers don't get
written. This plan only names methods that carry a real procedure.


## Part 1: chaosdata

### Models (`chaosdata/models.py`)

```python
class ChaosDataset(models.Model):
    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=255, blank=True)
    source_format = models.CharField(max_length=16, choices=SourceFormat.choices)  # tar, ndjson, dump
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class ChaosDocument(models.Model):
    dataset = models.ForeignKey(ChaosDataset, on_delete=models.CASCADE, related_name="documents")
    identifier = models.CharField(max_length=255)   # the id the dataset gave, e.g. "<id>" from "<id>.json"
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [UniqueConstraint(fields=["dataset", "identifier"], name="chaosdocument_unique_identifier")]
        ordering = ["pk"]   # load order, which keeps pagination stable


class ChaosdataResourceStorage(ResourceStorageModel):
    # stores the LLM responses of discovery runs on chaosdata (decision 8)
    DGRESOURCES = [Tag(category="resource", value="schemadiscoverypromptresource")]
```

* `identifier` is a string because the dataset owns it. Slashes are rejected at load time because the detail URL
  uses `<str:...>`.
* Register both data models in the admin, with `data` shown read-only.

### Loading (`load_chaosdata`)

```
python manage.py load_chaosdata <dataset-slug> <path> [--format tar|ndjson|dump] [--name NAME] [--replace]
```

Everything happens in the command's `handle`, as one procedure:

1. **Choose the format.**
   * `tar` is the default. `tarfile.open(path, "r:*")` detects the compression, so `.tar.xz`, `.tar.gz` and
     `.tar.bz2` all work.
   * For `ndjson` and `dump`, raise `NotImplementedError("...")`. (`NotImplemented` is a constant, not an exception.)
2. **Read the tar archive** member by member, in memory through `extractfile`. Never extract to disk.
   * Only regular files whose basename matches `<id>.json` count. Directories, links, hidden files such as macOS
     `._*` files, and other names are skipped and counted.
   * Every file has to parse as JSON to exactly one object (`dict`). A list, a scalar, invalid JSON or a duplicate
     `<id>` fails the whole load with a `CommandError` that names the member. Nothing gets saved.
3. **Save** in one `transaction.atomic()`.
   * An existing slug without `--replace` is a `CommandError`. With `--replace`, the command deletes the dataset's
     documents first, in the same transaction.
   * Documents are collected and handed to `bulk_create` in batches of 500, so the 5,582 documents of
     `zi-opleidingen` never sit in memory all at once.
4. **Report** the counts of loaded and skipped files.

When `ndjson` and `dump` get implemented, each becomes a loop next to the tar loop that yields the same
`(identifier, data)` pairs.

### Endpoints

The endpoints are a Ninja API (`chaosdata/api.py`, `NinjaAPI(urls_namespace="chaosdata")`) mounted at `chaosdata/`
in `web/urls.py`.

`GET /chaosdata/<dataset-slug>/?page=<n>&page_size=<m>`

```json
{
  "dataset": "zi-functies",
  "count": 455,
  "page": 1,
  "page_size": 25,
  "num_pages": 19,
  "next_page": 2,
  "previous_page": null,
  "results": [
    {"id": "215287", "url": "/chaosdata/zi-functies/215287/", "data": {"...": "..."}}
  ]
}
```

* The listing returns full documents, so discovery makes one request per page instead of one per document.
* `page_size` defaults to 25 and has a maximum of 100. The zi documents are up to about 65 KB, so a page of 100 is
  already several MB.
* An unknown slug returns 404. A page that is out of range or not a number also returns 404, with a JSON body.
* `next_page` and `previous_page` are numbers, not URLs. Absolute URLs would depend on the host, and the Resource only
  needs the number.

`GET /chaosdata/<dataset-slug>/<document-id>/` returns `{"id", "dataset", "data"}`, or 404.

### `ChaosdataResource` (`chaosdata/resources.py`)

```python
class ChaosdataInputs(InputsValidator):
    dataset: str = Field(pattern=r"^[-a-zA-Z0-9_]+$")
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)


class ChaosdataResource(HttpResource):
    EXTRACTOR = Tag(category="extractor", value="django_client")
    INPUTS_VALIDATOR = ChaosdataInputs
    URI_TEMPLATE = "/chaosdata/{dataset}/"
    HEADERS = {"Host": "127.0.0.1"}   # decision 5

    def parameters(self) -> dict[str, str]:
        return {"page": "{page}", "page_size": "{page_size}"}

    def next(self) -> Self | None:
        _, data = self.content
        next_page = data.get("next_page") if self.success and isinstance(data, dict) else None
        if next_page is None:
            return None
        resource = self.__class__(config=self.config)
        resource.signature = resource.prepare_extract(
            dataset=self.signature.kwargs["dataset"],
            page=next_page,
            page_size=self.signature.kwargs["page_size"],
        )
        return resource
```

* `next()` returns a Resource that is prepared but not extracted, as `workflows/resources.py` does. The caller runs
  `.extract()` and has to use the Resource that call returns.
* The Resource has no `STORAGE`: the data is local and cheap to read again.
* Check in the implementation that the default values of `page` and `page_size` end up in the signature kwargs, so
  the placeholders get filled. If they don't, the command passes both explicitly.

### `discover_chaosdata_schema`

```
python manage.py discover_chaosdata_schema <dataset-slug> [--schema NAME] [--limit N] [--page-size N] [--reset]
```

`handle` is one procedure:

1. Look up the dataset, or raise a `CommandError`.
2. With `--reset`, delete the versions and rejections of the schema.
3. Build `ChaosdataResource().extract(dataset=slug, page=1, page_size=page_size)` and a `TransformProcessor` with the
   objective `{"@": "$.results", "id": "$.id", "data": "$.data"}`.
4. Run `SchemaDiscovery({"schema": name, "max_documents": limit}).discover(resource, transformer)`.
   * `--schema` defaults to `chaosdata:<slug>`.
   * A missing API key (`DGHttpNoAuthentication`) becomes a `CommandError` with a clear message.
5. Print the report, the rejections and the latest schema.

The processor uses its own Haiku prompt Resource, and `ChaosdataResourceStorage` stores the responses. Reruns over
the same data are cheap and reproducible, because identical prompts load from the database.

The dependency goes from `chaosdata` to `dgschemadiscovery` and never back.


## Part 2: dgschemadiscovery

### Models (`dgschemadiscovery/models.py`)

```python
class DatasetSchema(models.Model):
    name = models.CharField(max_length=255, unique=True)     # e.g. "chaosdata:zi-functies"
    created_at, updated_at


class DatasetSchemaVersion(models.Model):
    dataset_schema = models.ForeignKey(DatasetSchema, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()                    # 1, 2, 3, ... per schema
    json_schema = models.JSONField()
    anomaly = models.JSONField()                              # the document that caused this version
    errors = models.JSONField(default=list)                   # its errors against the previous version
    reconcile_rounds = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [UniqueConstraint(fields=["dataset_schema", "number"], name="...")]
        ordering = ["dataset_schema", "number"]


class DatasetSchemaRejection(models.Model):                   # decision 3
    dataset_schema = models.ForeignKey(DatasetSchema, on_delete=models.CASCADE, related_name="rejections")
    based_on = models.ForeignKey(DatasetSchemaVersion, null=True, on_delete=models.SET_NULL)
    document = models.JSONField()
    candidate = models.JSONField(null=True)                   # the last candidate schema, null if it never parsed
    failures = models.JSONField()                             # what still failed after the last round
    created_at = models.DateTimeField(auto_now_add=True)
```

* The empty starting schema is a constant and is not stored as version 0, so every version has an anomaly:

  ```python
  EMPTY_SCHEMA = {
      "$schema": "https://json-schema.org/draft/2020-12/schema",
      "type": "object",
      "additionalProperties": False,
  }
  ```

* Register all three models in the admin as read-only, with the JSON pretty-printed.

### Prompts (`dgschemadiscovery/prompts.py` and `dgschemadiscovery/prompts/`)

dgschemadiscovery owns the prompt Resource, the templates and the shape of the answer. It doesn't own where answers
are stored.

```python
class SchemaProposal(BaseModel):
    json_schema: str     # the full schema, serialised as JSON
    explanation: str     # a short note on what changed, for logs and the admin


class SchemaDiscoveryPromptResource(AnthropicPromptResource):
    DEFAULT_MODEL = Tag(category="llm", value="anthropic/claude-haiku-5-5")
    STORAGE = Tag(category="storage", value="django")
```

* **Storage:**
  * `AnthropicPromptResource` needs a storage to render its template, so the Resource declares `DjangoStorage`.
  * dgschemadiscovery has no `ResourceStorageModel`. Which table stores the responses is up to the project that runs
    discovery, which is Datagrowth's intended split.
  * Without such a table, `DjangoStorage` raises `ImproperlyConfigured` on load or save. The `SchemaDiscovery`
    docstring says so.
* **`json_schema` is a string, not an object.** Structured output needs closed object schemas, so a free-form schema
  object can't be described as an output field. The processor parses the string itself. Invalid JSON counts as a
  failed round, just like an invalid schema.
* **Templates:**
  * `update_schema.json.tpl` gets the current schema, the document and its issues. It asks for the smallest change
    that accepts the document, within decisions 1 and 2. Those rules are: closed objects, draft 2020-12, new
    properties optional, type drift as unions (`["integer", "string"]`), and no `format` or `pattern` guesses.
  * `reconcile_schema.json.tpl` gets the candidate, its schema problems and the failing documents with their issues.
    It asks for a schema that accepts all of them.
* **Rendering:**
  * Add a Jinja2 engine named `prompts` with `autoescape: False` to `TEMPLATES`. Its `DIRS` point at
    `dgschemadiscovery/prompts`.
  * Set `storage.template_engine: prompts` in the project's Datagrowth configuration. This is project wiring in
    `web/settings.py`, not part of either app.
* **Options:** `{"effort": "high"}` by default (decision 9), overridable through the processor's `prompt_options`.

### `SchemaDiscovery` processor (`dgschemadiscovery/processors.py`)

```python
class SchemaDiscovery(Processor):
    config = ConfigurationProperty(namespace="schema_discovery")
    # required: "schema" (the DatasetSchema name)
    # defaults: prompt_resource SchemaDiscoveryPromptResource, prompt_options {"effort": "high"},
    #           max_reconcile_rounds 3, accepted_sample_size 50, max_documents None, prompt_string_limit 200
```

`prompt_resource` is configurable mainly so tests can pass a fake. Check during implementation whether Datagrowth's
`ConfigurationProperty` accepts a class as a config value. If it doesn't, make it a private key
(`_prompt_resource`), as `TransformProcessor` does for `_objective`.

The processor has five methods. `discover` and `evolve` carry the procedure from the user's steps, and the other three
are reused in several places.

**`discover(resource, transformer) -> DiscoveryReport`**: the whole run, steps 1, 2, 6 and 7.

```
dataset_schema = get_or_create(name=config.schema)
versions = its versions as (number, anomaly), and schema = the latest json_schema or EMPTY_SCHEMA
accepted = deque(maxlen=accepted_sample_size); report = DiscoveryReport()

while resource is not None:                                      # (1) walk the pages
    if resource.result is None: resource = resource.extract()
    for document in transformer.transform_resource(resource):
        stop both loops when max_documents is reached
        issues = self.validate(schema, document)                 # (2)
        if not issues: accepted.append(document); continue
        candidate, failures, rounds = self.evolve(schema, document, issues, versions, accepted, report)  # (3)-(5)
        with transaction.atomic():                               # (6)
            lock dataset_schema with select_for_update()
            if failures: create DatasetSchemaRejection
            else: create DatasetSchemaVersion(number=last + 1, ...); schema = candidate; versions.append(...)
    resource = resource.next()                                   # (7) next page, then the next document
return report
```

* `select_for_update()` makes sure two concurrent runs can't create the same version number.
* `DiscoveryReport` is a dataclass with these fields:
  * `documents_seen`, `documents_valid`
  * `versions_created`, `rejections`
  * `prompts_sent`, `prompts_from_storage`
  * the token totals from `get_token_usage()`

**`evolve(schema, document, issues, versions, accepted, report) -> (candidate, failures, rounds)`**: steps 3 to 5 in
one loop.

```
candidate, problems = self.prompt("update_schema.json.tpl", {schema, document, issues}, report)   # (3)
for round in 0..max_reconcile_rounds:
    if candidate is not None: problems += self.check_schema(candidate)                   # (4) a valid, strict schema
    failures = documents among [*versions' anomalies, document, *accepted] where self.validate(candidate, ...) fails
    if not problems and not failures: return candidate, [], round
    if round == max_reconcile_rounds: return candidate, problems + failures, round
    candidate, problems = self.prompt("reconcile_schema.json.tpl",                       # (5)
                                      {candidate, problems, failures[:20]}, report)
```

**`prompt(template, context, report) -> (schema | None, problems)`**: one call to the LLM.

* Before rendering, documents in the context get strings longer than `prompt_string_limit` cut off with a marker.
  Values don't matter for discovering the structure, and the zi documents are mostly long texts. This is a small
  recursive function inside the method.
* Context JSON is serialised with `sort_keys=True, indent=2`, which gives the same prompt for the same input.
* The method extracts the Resource with `SchemaProposal` and `prompt_options`, then `close()`s it so the project's
  storage table keeps the response. It counts the prompt and its tokens in the report.
* An unsuccessful Resource (refusal, max tokens, HTTP error) and an unparseable `json_schema` are returned as
  problems, so they count as a failed round.
* Exceptions while preparing the request are not caught. Missing credentials (`DGHttpNoAuthentication`) reach the
  caller.

**`validate(schema, document) -> list[issue]`**: `Draft202012Validator(schema).iter_errors(document)` reduced to
`{"path": "$.a.0.b", "validator": "type", "message": "..."}`.

* Issues are sorted, which also keeps prompts stable.
* Messages are cut to 300 characters, because jsonschema puts whole values into them.

**`check_schema(schema) -> list[str]`**: `Draft202012Validator.check_schema` plus decision 1.

* An object without `"additionalProperties": false` is a problem, and so is `true` or `{}` as the whole schema.
* It walks the schema with a stack rather than through recursive helper functions.

The processor is registered under its name in `DgSchemaDiscoveryConfig.ready()`, so
`ProcessorFactory("SchemaDiscovery.discover")` works.

The document that is validated is the whole transformer output. The objective therefore decides which shape gets
discovered.


## Project wiring

* `INSTALLED_APPS` gets `chaosdata.apps.ChaosdataConfig` and `dgschemadiscovery.apps.DgschemadiscoveryConfig`.
* `TEMPLATES` gets the `prompts` engine, and the Datagrowth configuration gets `storage.template_engine: prompts`.
* `pyproject.toml`:
  * Add `jsonschema` to the dependencies, and add both apps to `packages.find`.
  * Add the prompt templates to `package-data`.
  * Ask the human to run `invoke runtimes.install`.
* `.gitignore` gets `/*.tar.xz`, so the datasets in the home folder stay out of git.
* `workspace.json`: add `DATAGROWTH_ANTHROPIC_API_KEY` to `environment`.
  * Only `discover_chaosdata_schema` and the end-to-end test need it. They give a clear message or skip when it is
    empty.
  * No new runtimes or command sets.
* Migrations only add tables, so the existing `migration` command set can run before or after the restart.


## Tests

* **chaosdata**
  * Loader tests build small `.tar.xz` and `.tar.gz` files in memory. They cover the happy path, skipped members,
    non-object JSON, invalid JSON, duplicate ids and `--replace`, and check that `ndjson` and `dump` raise
    `NotImplementedError`.
  * Endpoint tests create documents through the ORM. They cover page boundaries, `page_size` and its maximum,
    `next_page`/`previous_page`, 404s and the detail view.
  * `ChaosdataResource` is tested live: walk every page of 30 documents with `page_size=10`, and check that `next()`
    returns `None` on the last page.
* **chaosdata end-to-end**, with the real LLM (`chaosdata/tests/test_e2e.py`, decision 10). This follows
  `workflows/tests/test_e2e.py`.
  * Load `zi-functies.tar.xz` from the home folder with `load_chaosdata`, then run `discover_chaosdata_schema
    --limit 25` through `call_command`.
  * The command's output is printed: the report, the rejections and the final schema. There are no assertions on
    the result yet.
  * The test is skipped when `DATAGROWTH_ANTHROPIC_API_KEY` is empty or the archive is missing, so a normal test run
    stays offline.
  * The test database is thrown away afterwards, so stored responses aren't reused across test runs. To reuse them,
    run the commands against the development database instead.
* **dgschemadiscovery**, without LLM calls.
  * `validate` and `check_schema` get unit tests.
  * `SchemaDiscoveryPromptResource.prepare_extract` gets tests for both templates. They check that the prompt
    renders without HTML escaping, that the body asks for `claude-haiku-5-5` with effort `high`, and that
    `output_config.format` carries the `SchemaProposal` schema.
    * Nothing gets sent and nothing is stored.
    * The Resource gets a dummy `api_key` through its config, because the request is prepared with auth headers.
  * `dgschemadiscovery/tests/fakes.py` gets a scripted `FakeSchemaPromptResource` that returns queued
    `SchemaProposal`s and records the prompts it got.
  * The discovery loop runs over a fake document source and covers these cases:
    * a valid document makes no call
    * an update works the first time
    * an update works after reconcile rounds
    * an update is rejected after 3 rounds
    * invalid JSON in `json_schema`
    * an open object is refused
    * an unsuccessful prompt Resource leads to a rejection
    * long strings are cut in prompts
    * a rerun continues from the latest version


## Order of work

1. Dependencies, app registration, URL mounting, the `prompts` template engine and `.gitignore`.
2. chaosdata models, `load_chaosdata` and its tests. Load both zi archives locally as a check.
3. Endpoints and `ChaosdataResource`, with tests.
4. dgschemadiscovery models, `SchemaDiscoveryPromptResource`, the templates and `SchemaProposal`.
5. The `SchemaDiscovery` processor, with tests that send no requests and tests against the fake.
6. `ChaosdataResourceStorage`, `discover_chaosdata_schema` and the end-to-end test, ready for your human to run.


## Risks

* **Order dependence.** The schema you end up with depends on the order of the documents. That's acceptable for a
  first version and something to measure later, for example by running a shuffled order against the same data.
* **Prompt size.**
  * The zi documents are 10–65 KB each, mostly long texts.
  * Cutting strings to 200 characters keeps them small. Limiting reconcile prompts to 20 failing documents keeps
    those under the 100K input tokens above which Haiku 5.5 costs five times as much.
  * Long arrays of similar objects (`related`, `competentieClusters`) are kept whole for now. Trim them only if the
    first runs show it's needed.
* **Silent widening.** The LLM could make the schema so loose that discovery stops learning. Decision 1 covers this. A
  version whose schema accepts everything would show it, which is a cheap check to add to the report.
* **Cost and time at effort `high`.** Thinking at `high` makes each prompt slower and more expensive. `--limit 25`
  keeps the first end-to-end runs small.


## Implementation notes

The build differs from the plan above in these points:

* The prompt Resource and `SchemaProposal` live in `dgschemadiscovery/resources.py`. A module named `prompts.py` next
  to the `prompts/` template directory would be confusing.
* **`SchemaDiscoveryPromptResource` gives `llm` a default.** `DjangoStorage.load` doesn't pass `llm` when it rebuilds
  a Resource, so a stored prompt response failed to load without it. This is worth fixing upstream in Datagrowth.
* **`ChaosdataInputs` requires `page` and `page_size`.** Inputs that keep their default value don't end up in the
  signature kwargs, so the URL placeholders would stay empty.
* **Invalid `page` and `page_size` values return 422 from Ninja.** A page that is out of range still returns 404.
* **`SchemaDiscovery` registers itself.** `DatagrowthConfig` registers the processors of every app's `processors`
  module, so no `ready()` is needed.
* **The processor's prompt limits are configuration:** `max_failures_per_prompt`, `prompt_string_limit` and
  `issue_message_limit`.
* **`DatasetSchemaVersion` also stores the LLM's `explanation`.**
* **Errors:**
  * A template that can't be found or rendered raises a `RuntimeError`, instead of turning every document into a
    rejection.
  * HTTP errors of the prompt Resource are raised. A rerun continues where it stopped, and stored responses are
    reused.
* **`discover_chaosdata_schema` checks the API key before it starts.** Datagrowth only refuses a missing key and
    would send an empty one.
* **The end-to-end test reads `CHAOSDATA_E2E_LIMIT`**, 25 by default, to choose how many documents to discover from.
