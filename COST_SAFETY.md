# Cost safety

Every service that can cost money, what makes it cost, how someone could run it up, what stops that, and how to switch it off. The app starts with nothing paid switched on: email goes to the log, texts to the log, payments to a test checkout or off, drive times are straight-line estimates, and staging is the default for a new Render blueprint (SETUP.md, Deploying). **Nothing in this repository buys, upgrades or activates anything.**

Prices change and aren't repeated here (SETUP.md has Render's, as of writing). The controls below are in the code; the alerts are settings in each provider's own dashboard, which only the owner can make, so each is listed under **Owner**.

| Service | What costs | How it could be run up | What stops it in the app | Owner: alert and shutdown |
| --- | --- | --- | --- | --- |
| **Render**: app, database, disk, daily run | A fixed price per resource (plan sizes in `render.yaml`) | Traffic doesn't raise a fixed plan's price; a bigger plan or extra services would, and only the owner can pick them | Rate limits on the expensive paths (below); uploads capped | Turn on billing alerts. Shutdown: suspend the service |
| **File bucket** (uploads and backups) | Storage by the GB, plus requests and downloads | Uploading a lot | Only signed-in people upload. Photos 10 MB, videos 50 MB and 60 s, documents 25 MB. A company's total by its plan (`plans.py`), refused beyond it | Provider budget alert. Shutdown: revoke the bucket key (uploads then fail) |
| **Email** (SMTP provider) | Per message, or a tier | The public forms that send email: password reset, verification, invitations | Reset: per address 1 a minute and 5 an hour, and per visitor the sign-in limit (10 a minute, 50 an hour). Verification resend: per account. Invitations need a manager. Demo copies never send | Provider quota alert. Shutdown: revoke the SMTP password |
| **Text messages** (Africa's Talking or Twilio) | Per message | Making the app text people | `log` by default, which sends nothing. A company must be on Professional or Business and switch texts on; a monthly cap (Professional 200, Business 1,000); customers can opt out; demo companies never send. Texts are sent for events (reminders, "on my way", service due), never on a visitor's request | Provider balance alert. Shutdown: `SMS_BACKEND=log` |
| **Paystack** (plan payments) | Fees on each payment, taken from what customers pay | Card testing through checkout | Only a signed-in manager starts a checkout; the price comes from the server; live keys are refused (test keys only); webhooks are verified and counted once. No money moves until live payments are switched on on purpose | Paystack's own alerts. Shutdown: `BILLING_PROVIDER=none` |
| **OpenRouteService** (drive times) | Per request beyond a free quota (500 route matrices a day on the free key) | Any manager's screen asks for a plan, and each plan asks the service | The key stays on the server. 25 points at most per call; a budget per company (20 a minute, 300 a day) and for the site (35 a minute, 450 a day), after which plans use straight-line estimates. 8 second timeout | Provider usage alert; set `ROUTING_SITE_LIMIT` to your plan. Shutdown: remove `ROUTING_API_KEY` |
| **Map tiles** | Depends on the provider | A busy site fetching tiles | The default is OpenStreetMap's own server, whose policy rules out a busy production site. **Choose a provider before launch** (`VITE_MAP_TILE_URL`, SETUP.md, Maps) | Provider's usage alert |
| **Sentry** (errors), optional | Events beyond a free quota | An error that happens on every request | Only errors are sent, not requests; stack and path only | Quota alert in Sentry. Shutdown: remove `SENTRY_DSN` |
| **GitHub Actions** | Free for a public repository; minutes beyond a quota for a private one | A pull request that runs long | A time limit on every job; a newer push cancels the older run | Check the repository's plan |
| **Domain and DNS** | Yearly | | | Renewal reminder |

Not paid, but limited so one account can't exhaust the app: the public API (120 a minute, 5,000 a day per key), outbound webhooks (10 per company; 6 tries, then given up; 8 second timeout; 50 seconds per run), automations (200 a hour per company), data exports (3 an hour), demo copies (10 an hour per visitor, 24 hours' life, a ceiling on how many exist), wrong feedback links (20 an hour per visitor, so links can't be guessed), lists (at most 1,000 rows unless paged).

## Known gaps

- Reset and verification emails have no site-wide ceiling: a determined person using many addresses and many sources could send many. Each recipient gets at most 5 an hour and each source 50. A provider quota alert is the backstop.
- The limits are in the database (`auth_attempt`), so they hold across restarts and processes, but they are per deployment, not per provider account. Run one app per provider key, or divide the budgets.
- Whether the free quotas above are still current is the provider's to say: check them before relying on the numbers.
