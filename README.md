# Twochi

A couple's virtual pet game: each pet is a loving caricature of one partner, cared for by the other.

Architecture and conventions: [docs/arquitectura](docs/arquitectura/).

## Running it locally

1. `just up` starts local Supabase with the seed's fictional couple (`alice@twochi.test` and `bruno@twochi.test`, password `twochi-local`) and the AWS emulator ([ADR 0025](docs/adr/0025-the-aws-emulator-for-the-local-worker-and-ci.md)) with the worker's queue. `just down` stops both.
2. Start the API against it. `TWOCHI_ENVIRONMENT=local` gives the chat the development voice when there is no Anthropic key; without it the API runs as production, and with no key the chat stays off.

   ```sh
   TWOCHI_ENVIRONMENT=local \
   TWOCHI_SUPABASE_URL=http://127.0.0.1:55321 \
   TWOCHI_DATABASE_URL=postgresql://twochi_api:twochi-api-local@127.0.0.1:55322/postgres \
   TWOCHI_DATABASE_REQUIRE_TLS=false \
   uv run --locked uvicorn twochi_api.main:app --port 8000
   ```

   In a slot (`just slot`), take the ports from that slot's `supabase/config.toml` (`[api]` and `[db]`).

   For the pet's real voice (Sonnet 5.5), add `--env-file .env` to the `uvicorn` command. The gitignored `.env` holds `ANTHROPIC_API_KEY` from the `dev` workspace; in a slot, point at the main folder's `.env`. With the key, the chat talks to Sonnet in any environment, and every turn costs money: the `dev` workspace caps it at 10 $ a month. Without the key, local keeps the development voice. With `VOYAGE_API_KEY` in the same `.env`, the pet also recalls what it was told in other conversations ([ADR 0032](docs/adr/0032-the-pet-recalls-the-nearest-memories-the-speaker-may-read-and-records-what-it-was-given.md)); without it, it answers with no memories, and each turn costs a Voyage query.
3. The worker does the slow work a turn leaves behind, such as the conversation's rolling summary and, once a conversation has been left alone for 20 minutes, its memories (the worker sweeps for those when it starts and every 15 minutes, or every `TWOCHI_SWEEP_EVERY_SECONDS`). For the API to enqueue its jobs, put the `uvicorn` command of step 2 behind `uv run --locked python scripts/emulator.py exec --`, which sets the queue and the emulator's variables. To run the worker, `just worker` (it needs the dev Anthropic and Voyage keys, `ANTHROPIC_API_KEY` and `VOYAGE_API_KEY`, in `.env`, the main folder's one from a slot, and every summary and every extraction costs a little). Without the worker or the queue, the turn still answers. A slot does not start the emulator: run `uv run --locked python scripts/emulator.py up` in it before its queue tests.
4. Start the front with `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY` (from `supabase status`) and `TWOCHI_DEV_API_URL` pointing at the API, then `pnpm --filter @twochi/web exec vite`.
