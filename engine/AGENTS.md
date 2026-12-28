# Project Notes

MAS, the engine of MAS Desktop: a multi-agent system (backend/ Python service, frontend/ React UI,
docs/contract/ the shared API contract). See README.md for what it does and how to run it. All paths
here are relative to this folder.

- Python via uv (`uv sync --project backend`, `uv run --project backend ...`), never pip.
- Frontend via npm in `frontend/`; regenerate API types with `npm --prefix frontend run gen:api`
  after any change to docs/contract/.
- Never commit `.gitignore` or `.gitattributes`. Stage explicit paths only.
