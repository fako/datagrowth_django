## Workspace

You are working in a shielded workspace where your user has its own home on a Debian box with Python 3.12 as its main program. You are completely whitelisted for this environment and can do anything you want, except for leaving this sandbox and the home folder. Prefer the usage of Python when writing code or scripts, but the alternative is to ask your human to install more software for you.

## Project stack

The prefered stack for projects is:
* Python+Django+Ninja
* Postgres
* Redis
* Tika
* Invoke (CLI library in Python)
* Jinja2+HTMX+Tailwind

You are not required to use the full stack, but when picking a tool make sure the choice aligns with the prefered choices or consult your human.

## Python environment

This workspace uses `venv` as the project virtual environment. Keep Python dependencies in `pyproject.toml`, then ask your human to `invoke runtimes.install datagrowth_django <runtime>` from the control repository or run the equivalent inside this workspace:

```bash
python3 -m venv venv --copies --upgrade-deps
venv/bin/python -m pip install -e .
```

The supervisor-managed web process runs through `venv/bin/python`, so install dependencies there before expecting the service to start.
Static files are gathered through collectstatic and end up in staticfiles/

## workspace.json

`workspace.json` in the root of this repository is how you tell an installation how to run this project. It travels with the repository: the hub you work on and the production server read the same file. Keep it up to date whenever you add a runtime or a step that installing or deploying needs. Describe the project only: never a domain, a port, a secret value or a commit hash, because those belong to the installation.

| Key | Meaning |
|---|---|
| `name`, `module` | The project's human name and the module it proposes to run under |
| `repository` | The SSH URL of the git remote, for example `git@github.com:owner/project.git` |
| `branch` | The branch installations follow, or `null` for the remote's default |
| `runtimes` | One entry per process: `type` (`django`, `celery`), `module` (the Python package), `primary` (answers to the project's own name), `expose` (a label that makes another runtime reachable as `<label>-datagrowth-django.<zone>`) and `configuration` for the rest, such as `{"workers": 4}`, `{"queues": ["default"]}` or `{"beat": true}` for a `celery` runtime that also runs scheduled tasks |
| `environment` | Names of the environment variables the project needs set, without values. `configure` asks for each one the installation has no value for yet; an empty answer is a value too. Install and deploy never wait for them, so the project has to cope with one being empty. Leave out what the installation sets itself, such as `DJANGO_SECRET_KEY`, `POSTGRES_*`, `EMAIL_*` and `PUBLIC_*` |
| `command_sets` | Named lists of shell commands, run in the home directory with the virtualenv and `.env` loaded. They may ask for input |
| `file_storages` | Directories in the home directory that hold files which are data rather than code, such as `["media"]` for uploads in Django's `MEDIA_ROOT`. Backups archive them next to the databases, and restoring a backup or syncing with production's data brings them back. Paths are relative to the home directory, and no part may start with a dot. Keep them out of git, and keep files that can be regenerated, such as `staticfiles/`, out of them |
| `pre_install`, `post_install` | Command set name(s) run before runtimes first start, and after |
| `pre_deploy`, `post_deploy` | Command set name(s) run on every update: before runtimes restart on the new code (while the old code still serves), and after |
| `pre_data`, `post_data` | Command set name(s) run only on the hub, when your human syncs this workspace with a copy of production's data: before that data replaces the project's databases, and after, before `pre_deploy`. `post_data` is where the data is made to fit this branch, usually with the "migration" command set |

A hook takes one command set name or a list of names. For example, asset building usually belong in `pre_deploy`, and creating a first superuser in `post_install`. Command sets cannot install system packages: ask your human when you need one. Migrations are not part of deploy command sets, because removing columns needs a different timing than adding columns. Add a "migration" command set to allow running migrations and give the human instructions on what the timing should be.

After a sync with data nothing serves until the runtimes restart, so that timing problem does not exist there: naming the "migration" command set in `post_data` is the usual choice. Data hooks never run in production.

Adding, removing or renaming a runtime or an exposure, or changing a runtime's configuration, changes how the project is set up, and needs your human to run `invoke workspace.configure` on every installation. Changes to command sets and hooks go out with a normal deploy.

## Scheduled tasks

Periodic work runs through Celery beat. Beat is not a runtime of its own: a `celery` runtime runs it inside its worker when its configuration in `workspace.json` holds `{"beat": true}`. Do not start beat any other way, such as with a bootstep of your own. Like any change to a runtime's configuration, turning beat on needs your human to run `invoke workspace.configure`. Write the schedule in `beat_schedule` in the Celery app module (`web/celery.py` when the project was scaffolded with Celery), or in `CELERY_BEAT_SCHEDULE` in the settings, which replaces it entirely.

* **Beat stops whenever its worker stops.** Restarting, redeploying or stopping that worker stops scheduling too. A task that fell due in the meantime is not run once for every time it was missed: it runs once, late, when the worker is back. Write scheduled tasks so that a late run catches up on all the work that is waiting, rather than assuming it runs exactly on schedule.
* **Scheduled tasks go to the workspace's default queue, `datagrowth_django`.** That is also the queue a worker without `queues` consumes. Give a worker `queues` and the list has to include that queue, or the queue an entry names in its `"options"`. Otherwise scheduled tasks wait in Redis and nothing ever runs them.
* **Crontab times are UTC**, because the Celery app sets `timezone="UTC"`.

## Sending email

The installation gives this workspace an SMTP server to send email through. It is in the workspace's `.env`, so runtimes and your shell both have it:

| Variable | Holds |
|---|---|
| `EMAIL_HOST` | The SMTP server's host name |
| `EMAIL_PORT` | The port it accepts mail on |
| `EMAIL_HOST_USER` | The user to sign in with |
| `EMAIL_HOST_PASSWORD` | The password to sign in with |

* **The names are Django's own settings.** Read each into the setting of the same name in the settings module. Never write a server, user or password into code or settings.
* **They are absent when the installation has no server**, as on most development machines. Fall back to the console backend (`django.core.mail.backends.console.EmailBackend`) then, so sending email never crashes the project.
* **The encryption follows from the port.** Set `EMAIL_USE_TLS` for 587 and `EMAIL_USE_SSL` for 465, never both.
* **Do not list them under `environment` in `workspace.json`.** The installation sets them itself, and `configure` refuses a manifest that asks for them.
* **Your human sets the server, not you.** Running processes read the `.env` when they start, so a runtime has to be restarted after the server changes. Ask your human for that.

## How domains resolve

The installation decides the names this project is reached by, and they differ per installation. Never write a domain, zone or scheme into code or settings: read them from the environment the installation gives the runtimes it starts. Your shell gets the primary runtime's values too, so commands you run see what the web runtime sees.

| Variable | Given to | Holds | Use it for |
|---|---|---|---|
| `PUBLIC_URL` | web and worker runtimes | `<scheme>://<name>.<zone>`, the address a browser reaches this workspace at | absolute URLs: links in emails, redirects, callbacks |
| `PUBLIC_HOSTS` | web runtimes | every public name of that runtime, comma-separated | `ALLOWED_HOSTS` |
| `PUBLIC_ORIGINS` | web runtimes | the same names with their scheme, comma-separated | `CSRF_TRUSTED_ORIGINS` |

* **They only hold public names.** Add `127.0.0.1` and `.localhost` to `ALLOWED_HOSTS` yourself. That covers the internal `datagrowth-django.<runtime>.localhost` name the `/r/` router below uses.
* **`PUBLIC_URL` is absent while no runtime is primary**, so code that builds absolute URLs has to handle that.
* **Another container** (n8n, or another workspace's runtime) reaches a runtime at `http://runtimes.workspaces:7000/r/datagrowth-django/<runtime>/`. This address is the same on every installation, so it needs no variable. Use it in anything that might move, such as workflows.
* **Never call `datagrowth-django.localhost` from inside a container.** It resolves to the *calling* container's own loopback, so the mistake shows up as a refused connection rather than an unknown host.
* **Names are management's.** Do not hand-write nginx server blocks: they are generated and will be overwritten on the next `invoke runtimes.apply`.


Making commits
--------------

Do not add "Co-Authored-By" to commit messages when asked to make commits. Do not make commits on your own without permission.
