# Running MemOS locally for MemTrap

MemTrap now talks to a **self-hosted MemOS server** over HTTP at
`http://localhost:8000` (configurable via `MEMOS_BASE_URL`).

## 1. Get the MemOS server (separate from this repo)

```bash
git clone https://github.com/MemTensor/MemOS.git
cd MemOS/docker
cp .env.example .env        # then edit .env (see below)
```

Fill `.env` with an LLM provider key + embedder (MemOS uses these internally to
extract/consolidate memories). See `docker/.env.example-full` for all options.

## 2. Start it (Docker — recommended)

```bash
docker compose up
```

This launches the **MemOS API (:8000) + Neo4j + Qdrant**. Wait until the API is up.

(Without Docker: run Neo4j + Qdrant yourself, then from `MemOS/src`:
`uvicorn memos.api.server_api:app --host 0.0.0.0 --port 8000 --workers 1`)

## 3. Point MemTrap at it

In MemTrap's `.env`:
```
GEMINI_API_KEY=your_gemini_key_here
MEMOS_BASE_URL=http://localhost:8000
```

## 4. Verify

```bash
python sanity_check.py
```

## Notes
- Self-hosted MemOS needs **no auth header**.
- Each trial creates a fresh cube via `/product/create_cube`.
- OFF vs ON = the add `mode` field: `fast` (OFF) vs `fine` (ON).
  **Verify this actually changes what gets stored** before trusting results
  (run one `fast` and one `fine` add and compare the retrieved memories).
