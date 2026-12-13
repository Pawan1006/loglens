# M15: Sessions, per-person history and limits

## What this milestone does, in simple words

Before M15, anyone who opened LogLens could see every upload and every result on the server.
That is fine for one person on one laptop, but wrong as soon as two people use the same
server. M15 gives every person (every browser) their own private space. You see only your
uploads, your analyses and your reports. Other people's data behaves as if it does not exist.

There is no login. The first time you upload a file, the server creates an anonymous
"visitor" for your browser and remembers it with a cookie. The same browser keeps the same
visitor, so you can come back later and open your earlier analyses.

## How it works

- **The cookie.** `loglens_session` holds a random secret (32 random bytes, URL-safe). The
  server never stores the secret, only its SHA-256 hash, in the `visitors` table. If the
  database leaked, the hashes could not be turned into working cookies. The cookie is
  HttpOnly (page scripts cannot read it) and SameSite=Lax (other sites cannot make your
  browser send it on a form post). `LOGLENS_COOKIE_SECURE=true` adds the Secure flag and is
  needed when the app runs over HTTPS.
- **No writes on reads.** A visitor row is only created together with the first upload, in
  one transaction. Asking for a list or polling a job never writes anything. A forged cookie
  is not an error, it just means "no visitor", and the next upload starts a new session.
- **Ownership chain.** upload -> visitor, job -> upload, incident -> job. One helper per
  level (`owned_upload`, `owned_job`, `owned_incident`) returns nothing both when the item
  does not exist and when it belongs to someone else. Every endpoint turns that into a
  plain 404. A stranger cannot even find out that an id exists (never 403).
- **Ownership first.** The report endpoint checks ownership before it checks whether the job
  is finished. Otherwise "409 not ready" versus "404" would reveal which job ids exist.
- **Per-visitor duplicates.** "You already uploaded this file" is decided among the visitor's
  own uploads only. Otherwise uploading a file someone else has would reveal that they have it.
- **History.** The upload list returns, for each upload, its newest analysis (id, status,
  finish time), found with one extra query for the whole page. The page shows them in a
  "Your uploads" card. Open shows the earlier results again, Delete asks twice.
- **Limits.** At most 20 uploads and at most 2 waiting or running analyses per visitor
  (constants in `services/limits.py`). They protect the disk and keep one person from filling
  the single worker's queue. Repeating something that creates nothing new (the same file, an
  analysis that is already waiting) is never blocked by a limit.

## Problems we met, and how they were fixed

- A test that checks "every table gets deleted with an upload" failed because the new
  `visitors` table is not part of an upload's results. We skip that table in the check.
- Six older API tests failed after uploads became private. They created uploads with no owner
  or used a client with no cookie. This is the correct new behaviour, so the tests were
  changed to create a visitor and use its cookie.
- The report builder called the dashboard's endpoint functions directly, to guarantee the two
  show the same data. Adding the visitor to those functions broke it (seven failures). We
  moved the data-building code into plain helper functions that know nothing about visitors.
  The endpoints check ownership and then call the helpers, and so does the report.

## What the tests prove

- A visitor cannot read, analyze, list jobs of, delete, download a report of, or ask the AI
  model about another visitor's data (404 for every endpoint, for both "another visitor" and
  "no session"), and the model is never called for a stranger.
- Two visitors analyzing at the same time each get their own results. The single worker
  handles them one after another.
- Six visitors uploading at the same moment each end up with exactly their own upload.

## Limits and honest caveats

- Anonymous sessions are not accounts. Whoever holds the cookie owns the data. Clearing
  cookies, a private window or another browser means a new, empty history. There is no
  cross-device history and no password reset.
- Two people sharing one browser profile share one history.
- Old data is not cleaned up. Uploads of a visitor who lost their cookie stay on disk and in
  the database. Uploads made before M15 have no owner and are invisible to everyone. A
  retention job (delete after N days) is future work.
- One worker runs one analysis at a time, so with many visitors the queue grows. The limits
  keep it fair, not fast. Scaling would mean a different database (SQLite allows one writer)
  and several workers.
- The limits are constants, not settings, and there is no request rate limiting.
- There is no CSRF token. SameSite=Lax and the fact that every request that changes data is
  a POST or DELETE with a cookie that other sites cannot send cover the normal cases.

## Interview notes

- **Why a hashed session secret?** The cookie is a bearer secret, like a password. Storing
  only the hash means a database leak does not give anyone working sessions.
- **Why 404 and not 403?** 403 says "it exists but is not yours", which confirms the id.
  404 gives a stranger no information.
- **Why check ownership before the job state?** The order of checks decides what an outsider
  can learn. 409 before 404 would leak which jobs exist.
- **Why not create the visitor on every first request?** It would turn harmless reads and
  polling into database writes, and let bots fill the table. A visitor is created only when
  a real upload happens.
- **How would you add real accounts later?** Add a user table and attach visitors to users on
  login. All data is already keyed by visitor, so only the owner lookup changes.
- **What breaks first under load?** SQLite's single writer and the single worker. The next step
  would be Postgres plus a worker pool, the job queue table already supports that.