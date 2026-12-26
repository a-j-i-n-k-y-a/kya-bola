# Running it on a server

Works on any Linux machine with Docker: no part belongs to one cloud. 1 GB of memory is enough.

1. **Get the code:** `git clone` this repo on the server and go into the folder.
2. **Settings:** copy your `.env` to the server yourself. It holds the keys and is never in Git. Fill in `BOARD_PASSWORD`.
3. **Address:** in Tailscale, create an auth key and put it in `TS_AUTHKEY`. Turn the Funnel off on the old computer and rename or remove it there first. If the server gets the same name (`TS_NAME`), the public address stays the same and Sarvam needs no changes.
4. **Start:** `docker compose up -d --build`
5. **Check:** open the public address with `/health`, then the dashboard at `/` with any user name and your password.
6. **Move the data (optional):** `docker compose cp kyabola.db app:/app/data/kyabola.db`, then `docker compose restart app`.

**Run only one copy with `LIVE_CALLS=true`.** Two copies would both ring people.

Logs: `docker compose logs -f app`. Data and the address survive restarts, in the volumes `data` and `address`.
