# projects/

One folder per story type or series (created from the web UI), for example:

```
projects/
  horror_stories/
  motivation_stories/
  history_stories/
  ai_facts/
```

Each project keeps its own `config.json`, `prompts/`, `stories/story_NNN/`, `assets/`, `models/` and `output/`.
Your projects are **not** tracked by git (see `.gitignore`). Back this folder up like any other documents folder.
Change its location with `RF_PROJECTS_DIR` in `.env`.
