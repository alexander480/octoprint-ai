# Instructions for AI agents

An OctoPrint plugin that turns a description into a 3D model, and later a print. This repo is public.

Read [PLAN.md](PLAN.md) and [DECISIONS.md](DECISIONS.md) before changing anything. If a request goes against a decision, say so before building it.

## Where things are

- `plugin/octoprint_ai/`: the plugin. `__init__.py` has the routes, `pipeline.py` the GPT, build and repair loop, `static/` and `templates/` the page.
- `plugin/octoprint_ai/prompts/system_prompt.md`: the instructions sent to GPT.
- `worker/`: the locked-down container that runs the generated CAD code.
- `tests/plugin/`, `tests/worker/`: the tests.

## Run and test

```sh
docker compose up -d --build            # start, or rebuild after changing worker/
docker compose restart octoprint        # reload after changing plugin/
docker compose run --rm --build plugin-tests
docker compose run --rm --build worker-tests
```

Run both test suites before every commit. The page has no automated tests, so check page changes in a browser. Use a separate Compose project (`docker compose -p <name>` with another `OCTOPRINT_PORT`) for throwaway testing, so that nobody's own OctoPrint data is touched.

## Rules

- Work on a branch and open a pull request to `main`. Do not merge unless asked.
- Never call the real OpenAI API in tests. Use fake replies. `OPENAI_BASE_URL` points the plugin at a fake server.
- Never commit, log or display an API key, and never send one to the browser or the worker.
- Keep the worker without internet access and without secrets.
- Never start a print without a person approving it.
- Put everything GPT is told in `system_prompt.md`. Do not add hidden instructions in code.
- Do not give a method on the plugin class a name that OctoPrint sets itself, such as `_printer` or `_settings`. OctoPrint overwrites it.
- Keep parts saved by earlier versions working.
- When a decision or the plan changes, update `DECISIONS.md` or `PLAN.md` in the same pull request.
