# Development

How to set up, build, test and change the code. For developers and agents. Prefer a command to a paragraph.

## Set up

Install [uv](https://docs.astral.sh/uv/), then run this once per clone:

```bash
uvx prek install
```

It installs the commit hook. `uv run` installs the backend's packages when you first use it. The hook also checks shell scripts with ShellCheck and workflows with actionlint. To run it on every file, use `uvx prek run --all-files`.

## Backend

Run these in `app/backend`:

| Command | What it does |
| --- | --- |
| `uv run uvicorn todo_backend.main:app --reload` | Starts the API on http://127.0.0.1:8000, with its documentation under `/docs` |
| `./check.sh` | Runs every check that the `backend` job in CI runs |
| `./check.sh fast` | Formats and lints only, like the commit hook |
| `./test_image.sh` | Builds the production image and checks the running container, like the `image` job in CI. Needs Docker |
| `uv run scripts/generate_openapi.py` | Updates `openapi.json` after a change to the API |

`/livez` reports that the process runs, `/readyz` that it can handle requests. `/status` shows the commit from the environment variable `BUILD_COMMIT`.

## Pipeline

The scripts in `pipeline/` use only the Python standard library, version 3.12 or later, and need no virtual environment. Only the checkers need uv.

| Command | What it does |
| --- | --- |
| `pipeline/check.sh` | Checks formatting, lint and types, as CI does. Test files are not type-checked |
| `pipeline/check.sh fast` | Formats and lints only, like the commit hook |
| `python3 -m unittest discover pipeline/launcher` | Runs the tests of one folder; the others are `judge`, `review`, `setup` and `adr` |
