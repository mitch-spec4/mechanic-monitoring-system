# MechanicPro setup

This guide covers running MechanicPro locally, running the checks, the settings a production deployment needs, and deploying it (to Render by default; see [Deploying](#deploying)).

## Requirements

- Python 3.11 or newer
- Node.js 20 LTS or newer
- Git

## 1. Backend

From the repository root, in its own terminal.

**Windows (PowerShell)**

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
py seed.py
py -m flask --app run.py run --debug --port 5000
```

If PowerShell blocks the activation script, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` and activate again.

**macOS / Linux**

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python seed.py
flask --app run.py run --debug --port 5000
```

`seed.py` applies the database migrations and then loads demo data. It is safe to run more than once. Check the backend at http://127.0.0.1:5000/api/health, which returns `{"status": "ok", "database": "ok", "version": "dev"}`.

> **Upgrading from an older checkout?** Earlier versions created the database without migrations. The backend now stops with a message telling you so. Delete `backend/instance/mechanic_pro.db` and run `seed.py` again.

## 2. Frontend

In a second terminal, from the repository root:

```bash
cd frontend
npm install
cp .env.example .env.local      # PowerShell: Copy-Item .env.example .env.local
npm run dev
```

Open http://localhost:5173. The frontend calls `/api` on its own address, and Vite forwards those calls to the backend at http://127.0.0.1:5000 (change it with `VITE_PROXY_TARGET`). Keeping one address lets the secure session cookies work.

## Demo accounts (local only)

`seed.py` creates one demo company. Every demo account uses the password `password`, and has two-step sign-in turned on with the same authenticator key, `MECHANICPRODEMO2`. Add that key to an authenticator app on your phone (Google Authenticator, Microsoft Authenticator...: "enter a setup key", time-based) to get the codes; tick **Remember this device for 30 days** to be asked less often. A database seeded before two-step sign-in existed has no key: each account sets one up at its next sign-in.

| Role | Email |
| --- | --- |
| Manager (boss) | `james@mechanicpro.test` |
| Technician | `mitch@mechanicpro.test` |
| Technician | `amina@mechanicpro.test` |
| Technician | `brian@mechanicpro.test` |
| Customer | `abc@example.com` |
| Customer | `kenya@example.com` |
| Customer | `xyz@example.com` |

`seed.py` refuses to run when `APP_ENV` is anything other than `development` or `test`, so these accounts can't end up in production.

**Try the demo.** The homepage's **Try the demo** button (and **Try it as…** on each role card) gives every visitor a private copy of the same demo company, built by `backend/app/services/demo.py`. A bar along the bottom switches between the boss, a technician and a customer. Copies have no usable passwords (the button is the only way in), never send email and never take real payments, and are deleted 24 hours after they're made: whenever someone starts a new one, and by the daily clean-up below. One visitor (IP address) can start 10 an hour, and at most 300 exist at once. Unlike `seed.py`, this is safe in production.

**New companies.** Signing up from the homepage sends the new manager an email to confirm their address (the link works for 48 hours). Until they open it, a banner offers to send it again, and inviting people is refused, so an unconfirmed account can't make the app email strangers. A **Get set up** guide on the dashboard walks them through confirming the email, inviting a customer, adding a piece of equipment, inviting a technician and creating a job; each step ticks itself off, and the guide can be closed. Accounts that existed before email confirmation count as confirmed.

New technicians and customers join by invitation. The manager invites them under **Customers** or **Technicians**: the invitation is emailed with a link that fills in the form, and the code is also shown to share another way (for example on WhatsApp). The person can also use **Have an invitation code?** on the sign-in page. Codes work once, are tied to one email address, and expire after 7 days.

**Worksheets and checklists.** Managers create a checklist for each job type under **Checklists** (the demo data includes Repair, Inspection and Preventive maintenance) and pick the job type when creating a job. When the technician presses **Start work**, the checklist is copied onto the job and the timer starts; **Pause** and **Resume** stop and restart it. Open a job's **Worksheet** to add work notes, parts used, checklist ticks and the customer's service summary. **Complete** is refused until work is described and every required checklist item is ticked; completing fills in the service record the customer can review. Click any job title to see its full worksheet and history.

**Service requests and booking.** A customer sends a request from their dashboard (**Request service**): the equipment, what's wrong and how urgent. Its page opens with the free times for an inspection, a day at a time; they pick one and **Book**. The visit becomes a job assigned to a free technician (the one with the fewest visits that day), and the customer, the managers and the technician are told. A request goes Submitted → Inspection booked → Inspected → Repair booked → Completed: completing the inspection job shares what was found and its photos with the customer and offers times for the repair; completing the repair completes the request. Until a visit starts, the customer can move it to another free time or cancel the request; a manager can set the repair's length after the inspection, decline or cancel the request, or move a request on by hand (an inspection done outside the app, say). Cancelling a visit that hasn't started sends the request back a step, and the customer picks a new time. Managers find requests on the dashboard and under **Service Requests**.

Which times are offered is set under **Settings → Online booking** (managers): the days and hours visits can start in (Monday to Friday, 08:00 to 17:00 by default), how long an inspection takes (2 hours) and a repair usually takes (4 hours), the travel time kept free before and after each visit of a technician (30 minutes), the notice needed (24 hours) and how far ahead customers can book (14 days). Times start on the hour from the opening time and must end by closing time. A time is free while a technician has no other booked visit within the travel time of it; a visit with no technician yet takes one technician. Jobs a manager plans with just a due date don't block times. Bookings for one company are made one at a time on PostgreSQL, so two customers can't take the last free technician at once. A visit has to fit in one working day: longer repairs are planned by a manager.

The technician taps **On my way** on a booked visit (it works offline too, and is dated when it was tapped); the customer sees "On the way since 08:40" on the request's page and gets an email. Technician locations are never shown to customers. Customers also get an email and a notification when a visit is booked or moved, when work starts (notification only), when the inspection findings are ready, when the repair is done, and when a visit or the request is cancelled or declined. The daily run (below) sends a reminder the day before each visit, a reminder to book the repair 3 days after an inspection, and a follow-up the day after the work is done. Emails link to the request's page (`#/requests/12`), which asks to sign in first if needed.

**Messages.** Customers and managers talk under **Messages**: quotes, prices and changes of plan go there, not in the app's records. A manager sees every customer's conversation (unread ones marked) and can start one with any customer; a customer sees their own, with the company. Technicians aren't in it. Each message notifies the other side in the app; a manager's message is also emailed to the customer, once until they've read it, so a run of messages sends one email. The screen checks for new messages every 15 seconds. In the demo data, Kenya Motors has a visit booked for an inspection of its pump (Amina), XYZ Factory's mixer has been inspected and is waiting for the repair to be booked, and XYZ Factory has an unread message for James.

**Equipment, sites and planned maintenance.** A customer's page (managers) lists their **Sites**, the places they have equipment, with an address and notes for the technicians. Equipment has a type (Generator, Pump, or anything typed), a manufacturer, a site, an install date and notes; a new job on equipment with a site gets the site as its location. Click a piece of equipment's name, anywhere it's listed, for its page: its details, maintenance plans, documents, faults, every job on it, photos from those jobs, and its service history. Managers see everything; a customer sees their own equipment's page (plans shown, not changed); a technician sees the page of equipment they have or had a job on, from the job's page, and can open only their own jobs from it.

Documents (PDF, Word, Excel, text or photos, up to `MAX_DOCUMENT_MB`, 25 MB by default) can be added by managers, the customer and technicians who can see the equipment. They count towards the company's storage, download rather than open (photos open), and can be removed by a manager or whoever added them.

A **maintenance plan** says what's done and how often: every N days, weeks or months from its next due date (months keep the day, or the month's last day: 31 January + 1 month is 28 February). When a plan comes within its lead time of the due date (7 days by default), the daily run creates its job (Pending, for a manager to assign, at the equipment's site) unless there is already one for that due date, and tells the managers and the customer by notification and email, once per due date. A manager can also **Create the job now**, or **Mark done** a service done outside the app. Completing a plan's job, or marking it done, moves the next due date on from the day it was done. Switching a plan off pauses it; removing it keeps the jobs it made. Plans due or overdue show on the equipment's card as a reason it needs work.

A **repeat fault** is equipment that needed fixing twice or more in 90 days: completed jobs that weren't routine maintenance (no plan, and "maintenance" isn't in the job type), with an inspection and a repair for the same request counted once, plus older service records with a problem written down. It's flagged on the equipment's card and its page, so a manager can look for the cause. In the demo data, ABC Engineering has two sites, the generator's oil change is due in four days, the compressor's half-year service is weeks away, and XYZ Factory's mixer has a repeat fault.

**Insights (managers).** **Reports** starts with the company's totals, then **Insights** for a range of days on the company's calendar: the last 7, 30 or 90 days, this month, or any range up to a year. Everything on it follows the range:

- **Jobs completed**, created and cancelled. A job counts on the day its history says it was completed, which for work done offline is when it really happened, not when it synced.
- **Time to complete**: the median time from a job's creation to its completion, what the customer waited. The Excel file also has the average, and the hours worked per job.
- **Hours per technician**: time clocked in and time on jobs (worksheet time), each counting only the part inside the range (a night shift across the first midnight counts from midnight), with jobs completed, their median time to complete and their rating from reviews left in the range. Open shifts and running timers count up to now.
- **Jobs completed each day** (each week, by the Monday it starts, for ranges over 31 days), and by job type. Every column shows its number on hover or focus, and **Show as a table** lists them.
- **Repeat faults**: equipment fixed twice or more in the 90 days up to the range's last day (see Equipment above).

**Excel** downloads a workbook with a sheet each for the summary, the technicians, every completed job (customer, equipment, technician, created and completed times, hours), completed jobs over time, job types and repeat faults. **PDF** is the same page for sending on. Both are in the manager's own language with times on the company's clock, and each download is noted in **Activity**.

**Margin** (on Insights, and in both downloads): what the completed jobs in the range were charged, less what they cost. Jobs with nothing charged yet don't count towards it, and the tile says how many jobs are missing a pay rate or a part cost (their cost leaves those out).

**Team Map** asks for positions every 15 seconds while it's open. A position older than 15 minutes is faded: the technician's phone has stopped sending (the app is closed, or there's no signal).

**Long lists.** Jobs, service requests, service records, reviews and notifications load 25 at a time, newest first, with **Previous** and **Next**. Their search runs on the server, over the whole list (a job is also found by its customer's or equipment's name). Customers, technicians and equipment load whole and show 25 (or 10 customers' equipment) a page. A technician's own jobs load whole, because their phone keeps them for working offline. The manager's dashboard, which refreshes every 30 seconds, loads the newest 25 jobs and requests, the unfinished jobs and the counts, never the whole history. For the API: `GET /api/jobs?page=2&per_page=25&q=pump` returns `jobs` with `page`, `per_page`, `total` and `pages`; without `page`, the whole list comes back as before. `?open=1` keeps only unfinished jobs (or requests, on `/api/customers/requests`), and a manager can add `?mechanic_id=` to jobs and reviews for one technician.

**A technician's phone.** On a phone, technicians get a bar along the bottom (**Today**, **Jobs**, **Shifts**, **Alerts**, and **More** for everything else) instead of the sidebar; managers and customers keep the sidebar. The dashboard opens with **Today's jobs**: the job in progress (**Open**), paused jobs (**Resume**), then jobs due today or overdue (**Start work**). In the demo data, Mitch's generator job is in progress and Brian's mixer job is paused.

**Clock in and location.** Technicians must clock in before they can start or resume a job, and clocking out pauses any job in progress. The first time they clock in, they are asked to agree to location sharing. Clocking in needs a position; clocking out never does. While clocked in, a **Location on** sign is shown. A position is recorded at clock-in and clock-out, when a job starts, resumes or completes, and every few minutes while a job is in progress and the app is open. Nothing is recorded while clocked out. Phones stop sending positions when the app is in the background; only a native app could track in the background. Managers see clocked-in technicians under **Team Map**, and hours under **Shifts**, where they can set the clock-out time of a forgotten shift. In the demo data, Mitch and Amina are clocked in, and Brian is clocked out and hasn't agreed yet.

**Photos, videos and sign-off.** While a job is in progress or paused, the technician adds before, after and other photos and short videos on the job's page. Photos are shrunk on the phone to 1600 px (as JPEG) before upload. Videos can be up to 60 seconds and 50 MB; the length is checked on the phone and the size on the server. **Complete job** opens a sign-off pad: the customer types their name and signs with a finger, or the technician ticks **Customer not present** and says why. Either way it is recorded in the job's history. A completed job's page has **Share report** and **Download PDF** for the customer's report: the work done, parts, checklist, photos and signature, without hours. In the demo data, the conveyor inspection was signed by Grace Wanjiru. Locally, files are saved in `backend/instance/uploads`.

**Language, time zone and dark mode.** The app is in English (left to right) unless someone picks another language; today that's Kiswahili. Every signed-in screen has a language button in the top corner (**EN** / **SW**), and **Settings** has the same choice. It belongs to the account, so the screens, the emails and the notifications a person receives all use it, and it follows them to any device. The sign-in, sign-up and home pages have a small language picker too, remembered on that device.

On a first visit the app is in English, unless the phone or browser is set to Kiswahili (no location is looked up). If the device's clock is set to an East African time zone (Kenya, Tanzania, Uganda, Rwanda), a small card offers Kiswahili once; **Keep English** or **Tumia Kiswahili** and it isn't shown again on that device.

Managers set the company's **language** under **Settings**: invitations are written in it, and people who join start in it unless they picked a language on the join page. Everyone can still choose their own. A new company starts in the language its owner signed up in. Managers also set the **time zone** (every time in the app and on PDF reports is shown in it), **currency** and **units** (metric or imperial; used for location accuracy today). **Appearance** (light, dark or the device's setting) is kept per device and is light by default.

To change or add wording, wrap the English in `t("...")` (or `mark("...")` for lists) in the frontend, and `_("...")` (or `N_("...")`) in the backend; the checks below list any text without Kiswahili, which goes in `frontend/src/i18n/sw.ts` and `backend/app/i18n/sw.py`. Every form field uses `frontend/src/components/Field.tsx`, which ties the visible label, hint and error to the input for screen readers. What the API sends back is typed in `frontend/src/services/types.ts`; the `any` type isn't allowed (`npm run types:check`).

**Right-to-left languages.** None is offered yet, but the screens are ready: stylesheets use logical sides (`margin-inline-start`, `inset-inline-end`, `text-align: start`...) instead of left and right, so a language added with `rtl: true` in `frontend/src/i18n/index.ts` and `backend/app/i18n/__init__.py` mirrors the whole layout, arrows included. `npm run rtl:check` fails on a physical left or right; one that must stay (centring with `left: 50%`) says why in a `/* physical: ... */` comment on the same line. Sideways movement (`translateX`) is multiplied by `var(--inline-direction)`, which is -1 right to left.

**Kiswahili review (you do).** The Kiswahili was drafted without a native speaker; have one review it before launch. From `backend/`, `python -m app.i18n.review export kiswahili-review.csv` writes every text (app screens and server messages and emails) to one spreadsheet: where it shows, the English, the Kiswahili now, and empty **Better Kiswahili** and **Notes** columns. It opens in Excel or Google Sheets. The reviewer fills in **Better Kiswahili** only where the wording should change, keeping every `{placeholder}` as it is. Then `python -m app.i18n.review import kiswahili-review.csv` writes those changes into both files; it changes nothing if a row drops or adds a placeholder, or names a text that no longer exists, and says which rows to fix. Check the result with `git diff` and the two i18n checks below. The words "Technician", "Equipment" and "Site" are only on screen: the database and API still say mechanic, machine and location. Dark mode needs no extra CSS: write colours as usual and `frontend/scripts/dark-colors.mjs` gives each a dark partner at build time (mark a rule `/* light-only */` to keep it light, as the signature paper is). The look of the signed-in app (type, colours, cards, status pills, motion) is one layer, `frontend/src/styles/bold.css`, loaded after the page stylesheets: pages keep their layout CSS, and colour and type changes go in that file. Pages load on demand, but every stylesheet loads up front in the order listed in `frontend/src/styles/order.ts` (`bold.css` last): add a new stylesheet there too. The fonts (Inter and Plus Jakarta Sans) are bundled with the app, not loaded from Google.

**Testing location on a real phone.** Phones only share location with secure (https) pages. With the backend running, start the frontend with `npm run dev:phone` instead of `npm run dev`. Then open the `https://<your computer's IP>:5173` address it prints, on a phone on the same Wi-Fi. The certificate is self-signed, so the phone warns once: choose to continue. Also try it with location blocked for the site, and outdoors.

**Forgot password?** on the sign-in page emails a link to choose a new password. It works once, for 1 hour, and opening it also confirms the email address. The answer on screen is the same whether or not the address has an account. For someone who can't get to their email, the manager can still click **Reset password** next to them under **Technicians** or **Customers**; the person enters that one-time code under **Forgot password? → Have a reset code from your manager?** It expires after 24 hours. Anyone can change their own password under **Settings**. Changing or resetting a password signs that account out everywhere else.

**Two-step sign-in.** Everyone signs in with their password and a 6-digit code from an authenticator app on their phone. Anyone without it set up (new managers, people who just joined) is taken to a setup screen before anything else: scan the QR code (or type the key), confirm a code, and save the 10 backup codes shown once, each usable one time instead of a code. **Remember this device for 30 days** skips the code on that browser; changing or resetting the password forgets every remembered device. Under **Settings** people see whether it's on and how many backup codes are left, make new backup codes (asks for the password), or set it up on a new phone (also asks for the password, so someone at an unlocked computer can't move it to their own phone). A manager can **Reset two-step sign-in** next to a technician or customer who lost their phone and backup codes; the person is signed out and sets it up again at their next sign-in. A manager who lost both is reset from the server with `flask --app run.py reset-2fa their@email`. "Try the demo" copies don't ask for it. Outside production it can be turned off with `TWO_FACTOR_REQUIRED=0`; in production it's always on.

**When someone leaves.** **Remove** next to a technician under **Technicians** (or a customer's login, from the API) ends their access: they're signed out everywhere, can't sign in or reset their password, and their email address can be invited again. Anyone who never did any work is deleted outright. Anyone with history (jobs, shifts, records, messages, reviews) is kept as a name only, so that history still says who did it; they're left out of every list, of assignments and of the plan's technician count. A technician with unfinished jobs must have them reassigned first, and a manager can't remove themselves. Under **Customers**, **Delete** removes a customer with their sites, logins and messages, and on a piece of equipment's page **Delete** removes it with its documents and plans; both are refused once there's equipment or service history (mark equipment **Retired** instead). Each removal is in **Activity**.

**Lockout.** Five wrong passwords or codes in a row lock the account for 15 minutes, and its owner gets an email saying so. A right password and code resets the count.

**Activity log.** Managers see **Activity** in the sidebar: sign-ins, wrong attempts and lockouts, password and two-step sign-in changes, invitations, people joining and being removed, deleted jobs, customers and equipment, plan payments, exports and deletion requests, with who, when and from which IP address. Entries are kept for 12 months.

**Export your data.** Under **Settings**, a manager downloads everything the company has (after typing their password) as a ZIP: a CSV per kind of record (opens in Excel or Google Sheets), the same as one `data.json`, and a `files.csv` listing every photo, video and signature with a download link that works for 7 days. The files aren't inside the ZIP, as a company can have up to 100 GB. Passwords, two-step keys and backup codes are never exported. Text that starts like a spreadsheet formula (`=`, `+`, `-`, `@`) is written with a leading `'`, so a job title typed as a formula can't run when the file is opened; the Insights workbook stores such text as text. Three exports an hour per company (`EXPORT_RATE_LIMIT`).

**Your own data.** Under **Settings → Your personal data**, anyone (manager, technician or customer) downloads what the app holds about them as one JSON file. Technicians and customers also have **Ask to delete my account**, which notifies the company's managers and is recorded in the activity log; a manager then removes them as under *When someone leaves*. Both count against `EXPORT_RATE_LIMIT` per person.

**Deleting a company.** Under **Settings → Delete your company**, a manager types the company's name and their password. Everyone is signed out at once, a banner shows the deletion date to anyone who signs in, and any manager can **Cancel the deletion** for 30 days. After that, the daily clean-up deletes the company, its people and every file. Demo companies can't be deleted this way (they delete themselves).

**Privacy policy and terms.** `#/privacy` and `#/terms` show `backend/legal/privacy.md` and `backend/legal/terms.md`, linked from the homepage footer. **Both are placeholder text: replace them with your own before launch.** The first line of each is `Version: ...`; change it whenever the text changes. Signing up and joining a company need an **I agree** tick, and the version agreed to and when are saved on the account.

**Emails while developing.** In development nothing is sent: each email is written to the backend's log (look for `Email not sent (EMAIL_BACKEND=log)`), links included. Open the link from there to confirm an email or reset a password. See [Email](#email) for sending real emails.

## Routes and job costing

**Pins.** Routes need to know where things are. A manager puts the company's base (yard or office) on a map under **Settings**, and each customer site on the customer's page: click or tap the map, drag the pin, use the device's location, or type the coordinates. A job is where its equipment's site is.

**Planning a day (managers).** **Routes**, then a technician and a day. The plan takes that technician's unfinished jobs due on or before the day (or with no due date, or already under way) whose site has a pin. Visits with a booked time keep their times and are listed apart; jobs whose site has no pin are listed under **Not on the map**. The order: the nearest stop first, then any stretch of the route reversed while that shortens it (2-opt), which for a day's handful of stops is at or near the best. The day starts where the technician was last seen (clocked in, with a position from the last 2 hours), else at the base, else at the first stop, and ends at the last stop. The page shows the stops numbered on a map, each leg's distance and time, and what the order saves against the order the jobs are in now. **Use this order** saves it: the technician gets a notification, their Today's jobs follow it with **Stop 1**, **Stop 2**…, and **Today's route in Maps** opens the stops in order in Google Maps (the first 10: map apps take no more in one link). Every job's page has **Directions** to its site.

**Drive times.** With `ROUTING_API_KEY` set (a free key from [openrouteservice.org](https://openrouteservice.org/dev/#/signup): 500 route matrices a day), distances and times are real driving ones. Without a key, distances are straight lines × 1.3 driven at `ROUTE_AVERAGE_KMH` (25 km/h, city traffic): good enough to order the stops, but the times are rough and the page says so. If the service fails or is slow (8 seconds), the plan falls back to straight lines and says that too.

**Job costing (managers).** On the **Technicians** page, **Pay rate** sets what an hour of each technician's time costs the company. On a job's page, **Costs and margin** lists each technician's time on the job (from the worksheet) × their pay rate, each part × its unit cost (typed there), the total, what the customer was charged, and the margin. Anything without a rate or a cost is left out of the total and listed, so a gap never looks free. Amounts are in the company's currency (KSh), typed like `1500` or `1500.50`. Technicians and customers never see costs, rates or margins. The Excel download of **Insights** has each completed job's labour, parts, charged and margin columns.

In the demo data, routes start from DK Engineering's workshop in Industrial Area, every site has a pin, Mitch has the generator job under way and the compressor job due today, and the technicians' pay rates are KSh 600, 650 and 550 an hour. The conveyor inspection was charged KSh 12,000 and the mixer inspection KSh 6,500; the generator's thermostat has no cost yet.

## M-Pesa

Optional, off by default. Each company enters its own Safaricom Daraja details under Invoices, Tax and terms, and starts in the sandbox. `APP_URL` must be the site's https address (Safaricom calls back to it). Real money needs `MPESA_ALLOW_PRODUCTION=1`, which you set only after testing in the sandbox with real sandbox credentials. The request side (token, prompt, status query) has been run against Safaricom's sandbox; a callback arriving from Safaricom and a completed payment have not been seen yet, so do a full test with your own phone in the sandbox, and then a small real payment, before relying on it. `MPESA_RATE_LIMIT` (default `5 per minute;40 per day`) and `MPESA_CALLBACK_RATE_LIMIT` (default `120 per minute`) limit prompts and callbacks.

## Maps

The maps (the team map, the pin pickers, the route plan) come from [OpenFreeMap](https://openfreemap.org), which the visitor's browser asks directly. It is free, needs no key or account, and allows business use. It makes no promise to stay up and can stop without notice; the pins still show without it, and so they do in a browser that can't draw it (no WebGL 2). To use a provider with a guarantee instead, set these build settings to its picture (raster) tiles:

| Setting | What |
| --- | --- |
| `VITE_MAP_TILE_URL` | The provider's tile address, like `https://<provider>/{z}/{x}/{y}.png?key=<key>` |
| `VITE_MAP_ATTRIBUTION` | The credit the provider asks for (HTML allowed), shown on the map |

Empty means OpenFreeMap. These are **build** settings (the Docker image and `npm run build` read them), so after changing them, redeploy. On Render they are the app's environment variables of the same names. They end up in the page for anyone to read, so use a key the provider lets you restrict to your own address. The page's content policy lets maps load from any `https` address.

Drive times are a separate service (OpenRouteService, above) with its own budgets: `ROUTING_COMPANY_LIMIT` and `ROUTING_SITE_LIMIT` (see Environment variables). At most 25 stops are sent in one call; a longer day, or a spent budget, gets straight-line estimates.

## Services you offer

**The catalog (managers).** Under **Settings → Services you offer**, a company lists the work it does most, for example "Generator 500-hour service". Each service has:

- a name and description;
- the type of equipment it's for (empty for any equipment);
- a checklist from the **Checklists** page;
- its usual time;
- the skills the work needs (shown on its jobs; matching technicians to them comes later);
- how customers book it.

There are no prices: quotes stay in the chat.

**A job from a service.** On a piece of equipment's page, **Start a job** lists the services that fit it. One tap creates the job, unassigned, with the service's name, description, checklist and time, and opens it to assign a technician. The **Create job** form has **Start from a service**, which fills in the same fields; anything typed there wins. A job made from a service shows the service, its skills and the estimated time. Managers can change the estimate when editing the job.

**Customers booking a service.** On **Request service**, after choosing the equipment, a customer sees the services they can book for it, plus **Something else**:

| Booking | What happens |
| --- | --- |
| Managers only | Customers don't see it. |
| Customers book an inspection first | As for any request: a technician inspects, then the customer books the work. The work's length is the service's time unless a manager sets another. |
| Customers book it directly | No inspection: the customer picks a time for the work itself, as long as the service takes (Submitted → Service booked → Completed). |

The job for the work gets the service's checklist.

**Scheduling.** Times offered for a service's visit are as long as the service. On **Routes**, each stop shows its estimated time. The plan adds up the day's work (the stops' estimates and booked visits) plus the driving, and warns when that's more than the working day (the booking hours under **Settings → Online booking**).

**Changing or removing a service.** Changes apply to new jobs and requests only. A service that jobs or requests were made from can't be deleted: turn it off instead, so it stops being offered and its jobs keep it. Deleting a checklist leaves its services without one.

**In the demo data:**

| Service | Booking | Time | Checklist | Skills |
| --- | --- | --- | --- | --- |
| Generator 500-hour service | Directly | 3 h | Preventive maintenance | Generators, Electrical |
| Compressor full service | Directly | 2 h | Preventive maintenance | Compressors |
| Breakdown call-out | Inspection first | 2 h of work | Repair | |
| Conveyor belt replacement | Managers only | 4 h | Repair | Conveyors, Welding |

Mitch's compressor job was made from the compressor service. With the generator job (2½ h), his route for today shows about 4½ h of work.

## Custom forms and certificates

**Building a form (managers, Professional and Business plans).** The **Forms** page lists the company's forms; **New form** opens the builder:

- a name and description;
- **Jobs that get it**: any job types (from **Checklists**) and services (from **Settings → Services you offer**). A job gets every form in use that's on its job type or its service;
- **Required**: the job can't be completed until the form is;
- **A certificate**: the customer can see and download it once it's completed. Otherwise it's for the team only;
- the questions, in order. Each one is a section heading, text (short or long), a number, yes / no, a choice (one of a list), a date, photos, or a signature (drawn, with the signer's name), and can be marked required;
- **When to ask**: a question can be asked only when an earlier yes / no or choice question has a given answer ("Why not?" only when "Load test done" is "No"). A hidden question is never required, and its answer is dropped.

**Preview** shows the form as a technician sees it, with the show-and-hide rules working; nothing is saved.

**Changing a form.** Its name, jobs and settings change at once. Once a form has been filled in on any job, changing its questions makes a new version: forms already filled in keep the questions they answered, and new ones get the new version. A form that has been filled in can't be deleted; turn it off (**In use**) and it stops being added to jobs, while the jobs that have it keep it.

**Filling it in (technicians and managers).** The job's page has a **Forms** card listing its forms (Not started, Started, Completed by…). **Fill in** opens the form; only the questions its answers so far call for are shown. **Save** keeps a draft; **Complete the form** first checks that every required question shown is answered, and lists any that aren't. A completed form can still be corrected until the job is finished, and the job's history notes who completed it. Photos can be added once work has started (as on the worksheet). The assigned technician fills in their own jobs' forms; a manager can fill in any job's until it's finished.

**With no signal.** Forms work offline like the rest of the worksheet: answers and completion are saved on the phone, shown as "waiting to sync" and sent when the signal returns; photos upload on a good connection. If a form was changed in two places, the most recent change wins and the other goes into the job's history. A form's questions are kept with the job on the phone, so a form changed meanwhile is filled in with the version the phone showed.

**The PDF.** A completed form has a **PDF**: the company's logo and name, the customer, equipment, site and job, who completed it and when, each question that was asked with its answer, its photos and signatures, and the form's version. Managers and the job's technician can open any completed form's PDF; customers only certificates.

**Where customers see certificates.** On the job's page (**Certificates**) and on the equipment's page, which lists every certificate completed on that equipment's jobs, newest first. There, managers see every completed form, and technicians the ones from their own jobs (**Forms and certificates**).

**The logo.** Under **Settings → Logo**, a manager adds a PNG or JPEG of up to 1 MB. It's printed at the top of certificates and of the job's service report. A wide logo on a white background prints best.

**Plans.** On Starter, the **Forms** page is locked and no form can be filled in or required. Forms already filled in stay on their jobs, with their PDFs.

**Also:** the data export has `forms.csv`, `form_versions.csv` (each version's questions) and `form_answers.csv` (each form filled in on a job). Deleting a company deletes its forms, everything filled in and its logo.

**In the demo data:**

| Form | On | Required | Certificate |
| --- | --- | --- | --- |
| Generator load test certificate | Service: Generator 500-hour service | Yes | Yes |
| Inspection certificate | Job type: Inspection | No | Yes |
| Site safety check | Job type: Repair | No | No (team only) |

DK Engineering has a logo. The generator certificate shows the rule: its load and voltage questions appear only when "Load test done" is "Yes", and "Why not?" only when it's "No". Brian completed the inspection certificate on the conveyor inspection, so XYZ Factory can download it from the conveyor's page. His mixer repair has the site safety check, not started yet.

## Crew jobs, team notes and mentions

**Crews (managers, Professional and Business plans).** A job has one **lead** technician (the one it's assigned to) and, if it needs more hands, a **crew**. On the job's page, the **Crew** card lists the other technicians: tick the ones working with the lead and **Save crew**. Those added are notified, and so are those taken off. A crew needs a lead first, and a finished job's crew can't change.

**Who does what.** The lead moves the job through its statuses (Start, Pause, Complete, On my way), as before. Crew members see the job in their list (marked **Crew**), open its worksheet and add parts, photos, ticks, notes and forms. Each technician clocks **their own time**: once the lead has started the job, a crew member taps **Start my time** and **Stop my time**, and must be clocked in. Pausing, completing or cancelling the job stops everyone's time; a crew member clocking out stops theirs. Two people working side by side each have their own hours, so their time entries may overlap each other's (but not their own). Making a crew member the lead takes them off the crew; the lead can't be unassigned while there's a crew.

**Taken off a crew.** Their access to the job ends at once and their running time stops; what they did stays on the worksheet. Changes they made offline before being taken off are still accepted, as with a reassigned job. Removing someone from the team takes them off the crews of unfinished jobs.

**Team notes.** Notes on a job's history and on a piece of equipment (**Team notes** on its page) are for managers and technicians only: customers never see them, and they're never deleted. Technicians see notes on equipment they have (or had) a job on.

**Mentions.** Under a note, **Notify** lists the company's managers and technicians: tick the ones to tell, and each gets a notification ("You were mentioned") with the note. You're never notified of your own note. Job notes with mentions work offline like other notes.

**Also:** crew time shows on the job's worksheet and counts in job costing like anyone else's. Crew time start and stop need a signal (the lead's Start and Pause still work offline). The data export has `job_crews.csv` and `equipment_notes.csv`; deleting a company deletes both. On Starter, the Crew card is hidden and the API refuses crew changes; crews already set stay as they are.

## Customer feedback

**The email.** When a job with equipment is completed and its customer has an email address, the customer gets "How did we do?" with a link to rate the work from 1 to 5 and add a comment. No sign-in is needed: the link is the key. It works once and for 30 days, only its hash is stored, and wrong links are limited per address (`FEEDBACK_RATE_LIMIT`, 20 an hour by default). The email is in the customer's language (their account's, else the company's).

**When it's sent.** Under **Settings → Customer feedback**, a manager chooses how many days after completion (0 to 14; 1 by default). With 0 it goes as the job is completed; otherwise the daily run sends it once the days have passed. The emails can be switched off there too. Demo companies never send email.

**What a rating does.** The technician and managers are notified, as with a rating left in the app. A **1 or 2** alerts every manager in the app and by email ("Low rating"), with the comment, so someone can call the customer. A **4 or 5** shows the customer the company's **public review page** (Google, Facebook…) if one is set in Settings, to leave a public review too. A customer who rates the job in the app instead isn't asked again, and the same alerts apply.

**Ratings on the dashboard.** The team list shows each technician's average rating and how many reviews it's from; the side bar shows the company's average. Both are real averages of the ratings given.

**Also:** the data export has `feedback_requests.csv`; deleting a company deletes them.

## Meters and maintenance by reading

**Meters (Professional and Business plans).** On a piece of equipment's page, a manager adds meters under **Meters**: a name ("Engine hours", "Odometer") and a unit (hours, km, miles or cycles). A meter that's no longer used can be switched off; one with no readings or plans can be deleted.

**Readings.** Managers and technicians record readings on the equipment's page, and technicians on the job's worksheet (**Meter readings**), which links the reading to the job. A reading can't be lower than the one before it, nor higher than a later one, unless it's marked as a **reset** (meter replaced or zeroed). Readings are never deleted. The page shows each meter's latest reading, its history as a line (broken at resets; hover or tab to a point for its value) and as a table. Customers see the readings but can't add any. Equipment with readings counts as having history, so it can't be deleted.

**Plans by reading.** A maintenance plan **comes due** by date (as before), by meter reading ("every 250 hours"), or by **whichever comes first**. By reading, it has a meter, an interval and the reading for the next service (by default one interval on from the latest reading). When a reading comes within 10% of the interval before that (225 hours into a 250-hour interval), the plan is **due**: its job is created (unless one is already open) and the managers and the customer are told, once per service. At or past it, the plan is **overdue**. Completing the job, or **Mark done**, moves the next service one interval on from the latest reading (and, for "whichever comes first", the date on too). A reset keeps the distance still to go, counted from the new value.

**Also:** the daily run still handles the date side of plans; the reading side happens when a reading is saved. The data export has `meters.csv` and `meter_readings.csv`; deleting a company deletes them.

**In the demo data:** the Compressor C-55 has a **Running hours** meter with four readings (3,180 now) and a **500-hour service** due at 3,500, so a reading of 3,450 or more brings it due.

## Downtime, failure codes and reliability

**On the Business plan.**

**Failure codes.** Each company has a list of **problems** (what went wrong), **causes** (why) and **actions** (what was done). It starts from a starter list in the company's language the first time it's needed (seven of each: "Won't start", "Wear and tear", "Replaced a part"…). Managers edit it under **Settings → Failure codes**: add codes, rename them (jobs that have a code show the new name), and switch them off (a switched-off code stays on jobs that have it but can't be picked again). On a job's page, the **Failure and downtime** card lets the technicians on the job, and managers, pick one of each. The job's history notes the change.

**Downtime.** On the job's card, or on the equipment's page (**Downtime**), **Equipment is down** starts a period and **Back up** ends it. A period started from a job is linked to it. A piece of equipment has at most one open period, and periods can't overlap. Technicians start and end periods; managers can also correct the times of finished ones. Equipment with downtime counts as having history, so it can't be deleted.

**The report.** Under **Reports**, below Insights and for the same range, **Reliability** shows:
- failures (each downtime period that started in the range);
- downtime hours (the part of every period inside the range; one still open runs to now);
- **mean time between failures** (hours up in the range divided by failures; for the whole company and for each type, every piece of equipment counts towards the hours);
- **mean time to repair** (the average length of the periods that have ended);
- the top failing equipment and each equipment type, and the most common causes and problems on jobs completed in the range.

It downloads as Excel or PDF, like Insights.

**Also:** the data export has `downtime.csv` and `failure_codes.csv`; deleting a company deletes them. Deleting an unstarted job keeps its downtime, without the link.

**In the demo data:** the Hydraulic Pump H-21 has been down for a day, and the Conveyor Line CL-4 stopped twice in the last two months.

## Smart scheduling and skills

**On the Professional and Business plans.**

**Skills and certificates.** A manager opens a technician from the dashboard's team list and adds their skills under **Skills and certificates**: a name ("Electrical", "Gas Safe"), and optionally a certificate number or issuer and an expiry date. Technicians see their own under **Settings**. An expired one no longer counts. The daily run reminds the technician (in the app and by email) and the managers (in the app) once per expiry date, from 30 days before it.

**Skills a job needs.** From its service (**Settings → Services you offer**, as before) and now also from its job type (**Checklists → Skills needed**).

**Suggested technicians.** On a job's page, managers see the technicians ranked, best first, with short reasons ("Has every skill needed · Clocked in · 3.2 km away · 2 open jobs"). The ranking goes:
- skills (anyone missing one comes after everyone who has them all);
- free at a booked visit's time;
- clocked in now;
- distance from their last position today to the site;
- fewest open jobs.

**Assign** is one tap. The manager always chooses: assigning someone without a needed skill is allowed, with a warning ("Mech One doesn't have every skill this job needs: Electrical.").

**The schedule.** **Schedule** in the side bar shows the week's open jobs by technician (rows, plus Not assigned) and day (columns). Dragging a job to another cell moves its due date and, for another row, who has it (with the same warning). Each job also has arrows to move it a day without a mouse. Jobs with no date are listed under the grid. Visits a customer booked keep their time and can't be dragged: move them from the request.

**Also:** the data export has `skills.csv`; removing a technician removes their skills; deleting a company deletes them all.

**In the demo data:** Mitch has Generators and Electrical (his certificate runs out in three weeks), Amina Compressors and Electrical, and Brian Conveyors and Welding, so Brian is first for conveyor work.

## Workflow automations

**On the Business plan.** **Automations** in the side bar holds the company's rules: "when this happens, do that", from fixed lists, with no code.

**When** (the trigger):
- a job is created, assigned or completed;
- a job is overdue, or due or booked tomorrow (checked by the daily run);
- a customer sends a request;
- planned maintenance comes due (by date or by meter reading);
- a customer gives a low rating (1 or 2).

**Only if** (optional, every one given must match): job type, equipment type, priority, customer.

**Then** (the action):
- email the customer;
- email staff, or notify them in the app (managers, or the job's technician);
- assign a technician (to a job nobody has yet);
- change the status (pause or cancel).

Messages can use `{job}`, `{customer}`, `{equipment}`, `{technician}`, `{status}`, `{due_date}`, `{company}` and `{app_link}`; nothing else in them is read as code.

**Ready-made rules**, added switched off the first time the page opens, in the company's language:
- **Send the report on completion**: emails the customer when a job is completed.
- **Chase overdue jobs**: tells the managers about each overdue job, once.
- **Remind before visits**: emails the technician about tomorrow's jobs.

**Safety.**
- No loops: what a rule does (an assignment, a status change) never sets off other rules.
- The daily triggers and "service due" run a rule once per job.
- Each company runs at most `AUTOMATION_HOURLY_LIMIT` rules an hour (200 by default); runs over the limit are logged as held back.
- A rule whose action can't be done (no customer email, a status the job can't move to) is logged as failed and changes nothing.

**What ran.** The page lists the last 100 runs with their result. Deleting a rule keeps its log lines. The data export has `automation_rules.csv` and `automation_log.csv`; deleting a company deletes them.

## Custom fields and custom statuses

**On the Business plan.** Under **Settings → Custom fields and statuses**:

**Custom fields.** Add fields to **jobs**, **equipment** or **customers**: a label and a kind (text, number, date, or a choice from a list). Values are checked against the kind. Managers fill them in on the record's page (**More details → Edit**); technicians see a job's and a piece of equipment's. Customers only see fields marked **Customers can see it**, and only when they're filled in. A field's kind can't change once made (values already given wouldn't fit); rename it, change its choices, or switch it off (its values stay, hidden).

**Filters.** The **Jobs** list has a filter for each choice field on jobs ("Shift: Night"). Through the API, `?field_<id>=value` filters a job list by any job field.

**Custom statuses.** A company's own name for a stage of a job, each a stage of one of the usual statuses: "Waiting for parts" is a stage of Paused, "Briefed" of Assigned. Managers and the lead technician pick it under the job's status (**Stage**). It can only be picked while the job is in that status, and it's cleared whenever the status changes. The state machine, the technician's buttons and every report go on using the usual status. Switching a custom status off takes it off the jobs that show it.

**Also:** a job's history notes custom field and stage changes. The data export has `custom_fields.csv` and `custom_statuses.csv`, and each job, piece of equipment and customer has a `custom` column with its values as JSON. Deleting a company deletes them.

## Multiple branches

**On the Business plan.** **Branches** in the side bar.

**Branches.** The first time an owner opens the page, a default branch (**Main branch**) is made and everything goes into it; the database migration does the same for companies that existed before. Owners add branches (a name and an address), rename them, and delete empty ones (never the default).

**Who and what is where.** Technicians, customers, equipment and jobs each belong to a branch. On the Branches page an owner moves:
- a technician;
- a customer, whose equipment and unfinished jobs go with them;
- a manager, which makes them that branch's **branch manager**, or back to **owner**.

There's always at least one owner. New records take a branch by themselves: a job its equipment's or customer's; equipment its customer's; anything a branch manager adds, or invites, theirs.

**Branch managers** see only their branch, everywhere: jobs, customers, equipment, technicians, requests, records, reviews, shifts, the map, reports and insights. This is enforced once for every request (`app/services/branches.py`), not route by route, and a test tries every route with an ID against another branch's records. Company-wide settings stay with owners: billing and payments, company settings, checklists, services, forms, failure codes, automations, custom fields and branches.

**Owners** see every branch, or one at a time with the **branch switcher** at the foot of the side bar (kept on the device and sent as `X-Branch-Id`). The Branches page compares the branches over the last 30 days: technicians, jobs created and completed, open jobs, hours clocked in, and average rating.

**Also:** the data export has `branches.csv` and a `branch_id` column on people, customers, equipment and jobs. Deleting a company deletes its branches.

## Text messages

**On the Professional and Business plans.** Under **Settings → Text messages** a manager switches them on. Customers then get a text, in their language:
- the day before a booked visit;
- when the technician taps **On my way**;
- when planned maintenance comes due (by date or by meter reading).

Customers can opt out under their **Settings**; managers can also do it for them (`sms_opt_out` on the customer).

**Numbers.** A customer's phone number is read with its country code (`+254 712…`) or the local way (`0712 345 678`), which takes the country from the company's currency (KES → +254, TZS → +255, UGX → +256…). A number that can't be read is skipped and logged.

**The monthly cap.** Professional sends up to 200 texts a calendar month and Business up to 1,000, counted on the company's clock. Over the cap, texts are held back and logged. The settings page shows "N of the cap this month" and the last 50 texts with what happened to each. Demo companies never send.

**Providers.** Behind one interface, chosen by `SMS_BACKEND`:

| `API_RATE_LIMIT` | `120 per minute;5000 per day` | Public API requests per API key |
| `UPLOAD_RATE_LIMIT`, `PDF_RATE_LIMIT`, `MESSAGE_RATE_LIMIT`, `REQUEST_RATE_LIMIT`, `INVITE_RATE_LIMIT` | `30 per minute;600 per day`, `20 per minute;400 per day`, `30 per minute;1000 per day`, `10 per hour;40 per day`, `20 per hour;100 per day` | Per signed-in person |
| `SMS_BACKEND` | Needs | Notes |
| --- | --- | --- |
| `log` (default) | nothing | Written to the server log; nothing is sent or paid for. Development, tests and staging. |
| `africastalking` | `SMS_USERNAME`, `SMS_API_KEY`, optional `SMS_SENDER` (your sender ID) | Africa's Talking, for East and West Africa. |
| `twilio` | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `SMS_SENDER` (the from number) | Twilio. |
| `whatsapp` | `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID`, `WHATSAPP_TEMPLATE` (an approved template with one body variable), optional `WHATSAPP_LANGUAGE` | WhatsApp Business Cloud API. Only template messages are sent. **Not tested against Meta**: the tests use a stand-in. |

The app refuses to start if a provider is chosen without its keys. Texts cost money with either provider: pick one that covers your countries, decide how to price SMS for your customers, and keep the plan caps in `app/services/plans.py` in line with that. Opt-outs can also be made in the app.

**Replies (STOP / START).** Set `SMS_INBOUND_TOKEN` to 24+ random characters, then give the provider this address for incoming messages: `https://<your site>/api/sms/inbound/<SMS_INBOUND_TOKEN>`.
- Africa's Talking: the SMS inbox callback URL. Twilio: the number's "A message comes in" webhook (HTTP POST). WhatsApp: the app's webhook callback URL, with the same token as the verify token, subscribed to `messages`.
- While the token is set, every text ends with "Reply STOP to stop these texts." (in the customer's language).
- A reply of STOP, STOPALL, UNSUBSCRIBE, CANCEL, END, QUIT or ACHA opts that number out of texts; START, UNSTOP or ANZA opts it back in. Every customer with that number is changed, in every company. Other replies are ignored (logged only).
- Without the token the address answers 404. Requests are limited by `SMS_INBOUND_RATE_LIMIT` (default `120 per minute` per IP). Provider signatures are not checked: the token in the address is the secret, so keep it out of logs and screenshots, and change it if it leaks. **Not tested against the real providers**: the tests post what their documentation describes.

**Also:** the data export has `text_messages.csv`; deleting a company deletes them.

## AI assistant

Off by default. To use it set `ANTHROPIC_API_KEY` on the server (a key from the Anthropic Console, with a spend limit set there), then a manager switches it on under **Settings → Assistant**. Technicians and managers then get an **Assistant** card on each job: they ask a short question and get a short answer based on the job, its equipment and the equipment's last three services. The job's text is sent to Anthropic to answer it, so say so in your privacy notice.

| Variable | Default | Meaning |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | empty (feature off) | Server-side only; never sent to the browser |
| `AI_MODEL` | `claude-haiku-5-5` | The cheapest current model; change it to trade cost for quality |
| `AI_MAX_QUESTION_CHARS` / `AI_MAX_OUTPUT_TOKENS` | `500` / `500` | Size of a question and of an answer |
| `AI_RATE_LIMIT` | `5 per minute;30 per day` | Per signed-in person |
| `AI_COMPANY_MONTHLY_CAP` / `AI_SITE_MONTHLY_CAP` | `300` / `5000` | Questions a month that call the model, per company and for the site |

The same question about an unchanged job within 7 days is answered from the log and costs nothing. Answers are shown as plain text with a note that an AI can be wrong. **Not tested against the real API**: the tests replace it with a stand-in.

## Virus scanning of uploads

Uploads are always checked for the right file type by their first bytes. To also scan them with ClamAV, run a `clamd` and set `CLAMAV_HOST` (and `CLAMAV_PORT`, default 3310): each upload is then streamed to it and refused if it finds something, or if the scanner can't be reached. Empty means no scan. **Not tested against a real clamd**: the tests use a stand-in.

## Customers with several contacts

A manager can invite more people from the same customer (**Customer → Contacts**) and choose for each whether they can see and pay quotes and invoices, approve quotes, and ask for service. They all see the customer's equipment, jobs and messages.

## Email notices

Each person can turn off reminders and chat-message emails under **Settings → Email notices**. Emails about their account and security (sign-in codes, password resets, invitations) are always sent.

## Calendar feeds, API and webhooks

**On the Business plan.**

**Calendar feeds.** A technician opens **Settings → Your jobs in your calendar → Make my calendar link** and subscribes to the link in Google Calendar (From URL), Outlook (Subscribe from web) or Apple Calendar. The feed (`/api/calendar/<token>.ics`, iCalendar) lists their unfinished jobs, theirs and their crew's: booked visits at their time, others all day on their due date. Only a hash of the link is stored, and making a new link ends the old one.

**API keys.** Under **API & Integrations**, an owner makes a key with a name and scopes (`jobs:read`, `jobs:write`, `equipment:read`, `customers:read`, `requests:read`). The key (`mp_…`) is shown once and stored as a hash, and can be revoked. Making and revoking keys, and every change made through the API, go into the activity log.

**The API (v1).** `https://<your site>/api/v1` with `Authorization: Bearer <key>`; `GET /api/v1` lists it.

| Request | Scope |
| --- | --- |
| `GET /api/v1/jobs` (`?status=`, `?page=`, `?per_page=` up to 200), `GET /api/v1/jobs/{id}` | `jobs:read` |
| `POST /api/v1/jobs`, `PATCH /api/v1/jobs/{id}` (title, description, priority, job type, due date) | `jobs:write` |
| `GET /api/v1/equipment`, `/api/v1/equipment/{id}` | `equipment:read` |
| `GET /api/v1/customers`, `/api/v1/customers/{id}` | `customers:read` |
| `GET /api/v1/requests`, `/api/v1/requests/{id}` | `requests:read` |

Everything is limited to the key's company. Statuses aren't changed through the API: they stay with people in the app. Each key may make `API_RATE_LIMIT` requests (default `120 per minute;5000 per day`); more get 429.

**Webhooks.** An owner adds an https address and the events it wants: `job.created`, `job.assigned`, `job.status_changed`, `job.completed`, `request.created`. The signing secret is shown once.

Each event is POSTed as JSON with these headers:
- `X-MechanicPro-Event`, `X-MechanicPro-Delivery`;
- `X-MechanicPro-Timestamp`;
- `X-MechanicPro-Signature: sha256=<HMAC-SHA256(secret, "<timestamp>.<body>")>`.

Check the signature (and that the timestamp is recent) before trusting a delivery. Rarely, the same delivery can arrive twice: ignore an `X-MechanicPro-Delivery` you've already had. Delivery is tried at once. Without a 2xx answer within 8 seconds, it's retried after 1, 5, 30, 120 and 720 minutes, then given up; the page shows the last ten deliveries of each webhook. Addresses must be https, and ones that resolve to private, local or cloud-metadata addresses are refused, when saved and again when sent: the connection goes to the very address just checked, and redirects aren't followed. New deliveries go once the response to whatever caused them has been sent, so nobody waits on an endpoint, and each run of deliveries starts no new try after `WEBHOOKS_TIME_BUDGET` seconds (50 by default); an endpoint that fails is tried once per run.

**Retries need a schedule.** `/api/cron/webhooks`, with the same `Authorization: Bearer <CRON_SECRET>` as the daily run, sends the retries that are due. Call it every few minutes from any scheduler; the daily run sends them too, so without it retries wait until the next day. It isn't in `render.yaml`, because an extra Render cron job costs money: add one if you use webhooks.

**Also:** the data export has `api_keys.csv` and `webhooks.csv` without the key hashes, signing secrets or calendar links. Deleting a company deletes its keys, webhooks and deliveries.

## Checks

```bash
# Backend tests (from backend/, with the virtual environment active)
pytest

# Confirm the migrations match the models
flask --app run.py db check

# Frontend type-check and production build (from frontend/)
npm run build

# Every text on screen is translatable and has Kiswahili (from frontend/)
npm run i18n:check

# No `any` types, and stylesheets that mirror for right-to-left languages (from frontend/)
npm run types:check
npm run rtl:check

# Every message the server sends has Kiswahili (from backend/)
python -m app.i18n.check

# Browser tests (from frontend/): starts a fresh seeded API and Vite, then drives the real UI
npx playwright install chromium   # first time only
npm run test:e2e                  # Chromium; also: npx playwright test --project=firefox|webkit|mobile
```

The browser tests need ports 5000 and 5173 free, so stop your dev servers first. They use `python3` (`py` on Windows) to start the API. If the backend packages are only installed in `backend/.venv`, point `E2E_PYTHON` at that interpreter, e.g. `E2E_PYTHON=../backend/.venv/bin/python npm run test:e2e`.

CI runs all of these on every pull request: the browser tests in Chromium, Firefox, WebKit (Safari's engine) and a phone-sized Chromium; the migrations, seed and a job workflow against PostgreSQL; and the Windows PowerShell steps above on Windows machines (the backend tests on one, the frontend build and browser tests on another).

## Database migrations

The schema is managed with Alembic (via Flask-Migrate). After changing a model:

```bash
flask --app run.py db migrate -m "Describe the change"   # review the generated file in migrations/versions/
flask --app run.py db upgrade
```

Commit the new migration file together with the model change.

## Environment variables

All backend settings live in `backend/.env` (see `backend/.env.example`).

| Variable | Development default | Production |
| --- | --- | --- |
| `APP_ENV` | `development` (set in `.env.example`) | Leave unset or set `production`. `staging`: production's security, with emails written to the log and the test checkout allowed, for trying a deployment before you have the keys. See [Deploying](#deploying) |
| `SECRET_KEY` | built-in development value | **Required**, random, 32+ characters |
| `JWT_SECRET_KEY` | built-in development value | **Required**, random, 32+ characters |
| `DATABASE_URL` | `sqlite:///mechanic_pro.db` (stored in `backend/instance/`) | **Required**, e.g. `postgresql://user:pass@host:5432/db` |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Your frontend origin(s); `*` is rejected. Defaults to `APP_URL`, which is right when the web app and the API are on the same site (as in the Docker image) |
| `JWT_ACCESS_MINUTES` | `30` | Access token lifetime |
| `JWT_REFRESH_MINUTES` | `10080` (7 days) | Refresh token lifetime |
| `SMS_BACKEND` | `log` | Text messages: `log` (nothing sent), `africastalking` or `twilio` (see Text messages) |
| `SMS_USERNAME`, `SMS_API_KEY`, `SMS_SENDER` | | Africa's Talking account, API key and sender ID; `SMS_SENDER` is also Twilio's from number |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | | Twilio's account and token |
| `SMS_INBOUND_TOKEN` | | 24+ random characters: turns on the address for STOP/START replies (see Text messages) |
| `SECURITY_CONTACT` | | An email address or `https://` page for reporting security problems; served at `/.well-known/security.txt`. Unset, that file isn't served |
| `SUPPORT_EMAIL` | | The inbox that gets **Settings → Report a problem** reports (who, company, severity, what happened, steps). Set it before a pilot; unset, reports are kept only in the company's activity log (the first 300 characters) |
| `AUTOMATION_HOURLY_LIMIT` | `200` | Workflow automation runs per company an hour; more are logged as held back |
| `FEEDBACK_RATE_LIMIT` | `20 per hour` | Wrong customer feedback links per IP. Stored in the database |
| `LOGIN_RATE_LIMIT` | `10 per minute;50 per hour` | Failed sign-ins per IP and per email; invitation and reset attempts per IP. Stored in the database |
| `TRUSTED_PROXY_COUNT` | `0` | Number of proxies/load balancers in front of the app, so rate limiting sees the real client IP |
| `STORAGE_BACKEND` | `local` | `s3` on any host whose disk doesn't last or that runs more than one server. See [File storage](#file-storage) |
| `STORAGE_LOCAL_DIR` | `backend/instance/uploads` | Where `local` mode keeps files |
| `S3_BUCKET` | | **Required** with `s3` |
| `S3_ENDPOINT_URL` | | R2: `https://<account-id>.r2.cloudflarestorage.com`; B2: `https://s3.<region>.backblazeb2.com`; empty for AWS S3 |
| `S3_REGION` | `auto` | `auto` for R2; the bucket's region for B2 and AWS (e.g. `us-west-004`, `eu-west-1`) |
| `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` | | **Required** with `s3`. A key that can only read, write and delete objects in this bucket |
| `MAX_PHOTO_MB` / `MAX_VIDEO_MB` | `10` / `50` | Largest photo and video accepted |
| `MAX_DOCUMENT_MB` | `25` | Largest equipment document (manual, certificate) accepted |
| `MAX_VIDEO_SECONDS` | `60` | Longest video the phone will upload |
| `BILLING_PROVIDER` | `test` | Leave unset: `none` (free trials only). `test` is refused in production; `paystack` takes test keys only. See [Plans and payments](#plans-and-payments) |
| `PAYSTACK_SECRET_KEY` | | With `paystack`: the **test** secret key (`sk_test_...`) from the Paystack dashboard |
| `APP_URL` | the first `CORS_ORIGINS` entry | **Required**: your site's `https://` address. Links in emails point here. On Render, defaults to the app's `onrender.com` address (`RENDER_EXTERNAL_URL`, which Render sets) |
| `EMAIL_BACKEND` | `log` (emails are written to the log) | `smtp` (the default, and required). See [Email](#email) |
| `EMAIL_FROM` | `MechanicPro <no-reply@mechanicpro.test>` | **Required**, e.g. `MechanicPro <no-reply@yourdomain.com>`, on a domain your provider has verified |
| `SMTP_HOST` / `SMTP_PORT` | / `587` | **Required** host; port from your provider |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | | From your provider (often an API key as the password) |
| `SMTP_SECURITY` | `starttls` | `starttls` (port 587), `ssl` (port 465) or `none` |
| `EMAIL_RATE_LIMIT` | `1 per minute;5 per hour` | Verification and password-reset emails to one address |
| `DEMO_RATE_LIMIT` | `10 per hour` | "Try the demo" copies one IP address can start |
| `CRON_SECRET` | | A long random value that turns on `/api/cron/daily` for a scheduler. See [Daily clean-up](#daily-clean-up) |
| `TWO_FACTOR_REQUIRED` | on | `0` turns two-step sign-in off outside production. Always on in production |
| `EXPORT_RATE_LIMIT` | `3 per hour` | "Export your data" downloads per company |
| `ROUTING_API_KEY` | | Optional. An OpenRouteService key for real drive times in route plans; without it, straight-line estimates. See [Routes and job costing](#routes-and-job-costing) |
| `ROUTING_PROVIDER` | `openrouteservice` | The routing service (the only one for now) |
| `ROUTE_AVERAGE_KMH` | `25` | The speed straight-line estimates assume |
| `ROUTING_COMPANY_LIMIT` | `20 per minute;300 per day` | Calls to the routing service one company may cause; past it, its plans use straight-line estimates |
| `ROUTING_SITE_LIMIT` | `35 per minute;450 per day` | Calls to the routing service the whole site may make (below the free key's 500 route matrices a day); set it to your plan |
| `SENTRY_DSN` | | Optional. Sends unexpected errors to Sentry. See [Errors, logs and the health check](#errors-logs-and-the-health-check) |
| `FRONTEND_DIST` | | Set in the Docker image (`/app/web`): the built web app, served by the backend on the same site |
| `MIGRATE_ON_START` | `1` in the Docker image | `1` runs the migrations as the container starts; `0` when the host runs them before each deploy (Render) |
| `WEB_CONCURRENCY` | `2` | Gunicorn worker processes in the Docker image. Raise it with a bigger server |
| `GUNICORN_THREADS` / `GUNICORN_TIMEOUT` | `4` / `180` | Threads per worker, and the seconds a request may take before gunicorn restarts the worker |
| `PORT` | `8000` in the Docker image | The port gunicorn listens on. Render sets it |
| `GIT_SHA` | | The deployed commit, shown as `version` by the health check and in error reports. On Render, `RENDER_GIT_COMMIT` is used instead |
| `BACKUP_*`, `RESTORE_DATABASE_URL` | | For the backup and restore scripts. See [Backups and the restore test](#backups-and-the-restore-test) |
| `TEST_OUTBOX` | | Browser tests only: keeps sent emails where the tests can read them. Refused in production |

Live positions taken during jobs are deleted after 30 days. The app removes old ones whenever new positions arrive; in production, also run the [daily clean-up](#daily-clean-up).

Generate secrets with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

The backend **fails closed**. If `APP_ENV` is not `development` or `test`, it refuses to start unless the secrets, database URL, CORS origins, `APP_URL` and email settings are all set properly. `postgres://` and `postgresql://` URLs are converted to the bundled `psycopg` driver automatically.

Frontend setting (`frontend/.env.local`, or the build environment):

| Variable | Purpose |
| --- | --- |
| `VITE_API_BASE_URL` | Optional. Defaults to `/api` on the same site. Set it only when the API is on another subdomain of the same site, e.g. `https://api.example.com/api` |
| `VITE_PROXY_TARGET` | Development only: where Vite forwards `/api` (default `http://127.0.0.1:5000`) |

## Email

The app sends three kinds of email: confirming a new manager's address, password-reset links, and invitations. Billing receipts and renewal reminders will use the same interface, in `backend/app/services/email.py`, chosen by `EMAIL_BACKEND`:

- **`log`** (development): nothing is sent; each email is written to the backend's log.
- **`smtp`** (production): sent through your email provider's SMTP server. Every major provider offers SMTP, so switching provider only means changing these settings.

To set up sending (you can wait until launch):

1. Create an account with an email provider, for example Resend or Postmark.
2. Verify your domain with them (they give you DNS records to add), so emails from `no-reply@yourdomain.com` aren't marked as spam.
3. Copy their SMTP settings into the environment. For Resend: `SMTP_HOST=smtp.resend.com`, `SMTP_PORT=587`, `SMTP_USERNAME=resend`, `SMTP_PASSWORD=<your API key>`. For Postmark: `SMTP_HOST=smtp.postmarkapp.com`, `SMTP_PORT=587`, and your server API token as both username and password. Check your provider's SMTP page for the current values.
4. Set `EMAIL_FROM` and `APP_URL`, then sign up a test company and check the confirmation email arrives.

If sending fails, the request still succeeds and the error is logged: signup carries on, and the manager can resend the confirmation from the banner. Accounts in demo companies never send email.

## Daily clean-up

Once a day, six things should be cleared away: demo companies whose 24 hours are up, uploads that were started but never finished, live positions older than 30 days, activity-log entries older than 12 months, the IDs of changes sent from phones' offline queues more than 30 days ago, and companies whose 30 days after a deletion request are up (with all their files). The same run sends the booking reminders: for visits today or tomorrow (in the company's time zone) not reminded yet, for repairs not booked 3 days after the inspection, and the follow-up a day after the work is done. It also creates the jobs for maintenance plans coming due, with their reminders, and renews paid plans ending within a day with the saved card (see [Plans and payments](#plans-and-payments)), with reminders of trials and cancelled plans ending soon. Each is sent once. Either:

- call `GET` or `POST /api/cron/daily` with the header `Authorization: Bearer <CRON_SECRET>` from your host's scheduler (Vercel Cron sends exactly this header when `CRON_SECRET` is set; on Render, the `mechanicpro-daily` cron job does it with `scripts/call_daily.py`), or
- run `flask --app run.py daily` from cron on the server itself: everything at once, the same as the URL. Each part also has its own command: `purge-demos`, `purge-uploads`, `purge-locations`, `purge-activity`, `purge-sync-requests`, `delete-due-companies`, `send-reminders`, `send-service-due` and `renew-plans`.

Run it in the morning, company time, so "tomorrow's visit" reminders arrive the day before.

If one part fails (the payment service is down, say), the others still run, and so does each renewal after a failed one. The run then lists the part under `failed` in its answer, the URL answers 500 and `flask --app run.py daily` exits with 1, so the host's cron shows it as failed; the error and its stack trace are in the log (and in Sentry when `SENTRY_DSN` is set). Running it again is safe: nothing is sent or charged twice. A renewal the provider hasn't decided yet (an M-Pesa prompt not answered) is asked about the next day, not charged again.

Without a `CRON_SECRET`, the URL doesn't exist.

## File storage

Photos, videos, signatures, documents and the company's logo are stored in one of two ways, chosen by `STORAGE_BACKEND`:

- **`local`** (the default) saves files on the server's disk, under `backend/instance/uploads` or `STORAGE_LOCAL_DIR`. Use it for development, or a single server with a lasting disk; back that folder up with the database.
- **`s3`** uses any S3-compatible bucket: Cloudflare R2, Backblaze B2, AWS S3 or MinIO. Use it on serverless hosts (their disks don't last, and they cap request sizes) and whenever more than one server runs the app.

How an upload works, in both modes: the phone asks the app to add a file; the app checks the type and size and replies with a signed link that is valid for 15 minutes and only accepts that file. The phone uploads to the link (the bucket, in `s3` mode, so videos never pass through the app). The app then checks the stored size again before the file appears on the job. Files are only ever handed out by the app after it checks the viewer's company and role; in `s3` mode it redirects to a link that expires after 5 minutes. Keep the bucket private.

Setting up a bucket:

1. Create a private bucket, and an access key limited to that bucket with read and write (object) permissions.
2. Set `STORAGE_BACKEND=s3` and the `S3_*` variables above.
3. Allow your site to upload from the browser with a CORS rule on the bucket. For R2 (bucket **Settings → CORS policy**) and AWS S3 (bucket **Permissions → CORS**):

   ```json
   [
     {
       "AllowedOrigins": ["https://app.example.com"],
       "AllowedMethods": ["PUT", "GET"],
       "AllowedHeaders": ["Content-Type"],
       "MaxAgeSeconds": 3600
     }
   ]
   ```

   For B2, add a CORS rule for the same origin that allows the `s3_put` and `s3_get` operations and the `Content-Type` header. Without the rule, uploads fail in the browser with a network error.

Uploads that are started but never finished (the app was closed, the signal dropped) are removed after a day by the [daily clean-up](#daily-clean-up).

Photos in a format the phone's browser can't open (for example HEIC in most browsers other than Safari) are refused on the phone with a message to choose a JPEG.

## Plans and payments

The homepage (`/`) shows the plans; **Get started** (or **Choose** on a plan) creates a new company with its owner as the manager. Plans, prices and what each plan includes are set in `backend/app/services/plans.py`, in Kenyan shillings; the homepage, signup, Billing and checkout all read them from there:

| Plan | Monthly | Yearly | Technicians | Storage | Also includes |
| --- | --- | --- | --- | --- | --- |
| Starter | KSh 1,500 | KSh 15,000 | 3 | 2 GB | Everything else in the app |
| Professional | KSh 4,500 | KSh 45,000 | 10 | 20 GB | Insights and exports; planned maintenance and reminders; custom forms and certificates |
| Business | KSh 12,000 | KSh 120,000 | 30 | 100 GB | Also route planning; job costing and margins |

**Extra technicians**, on any plan, are KSh 500 a month each (KSh 5,000 a year), chosen on Billing before paying. Yearly billing charges ten months (two months free).

**What every plan includes**: jobs, worksheets (time, parts, checklists, notes), equipment and customers, photos, videos, the customer's sign-off and PDF reports, clock-in and the team map, customer requests with booking and chat, offline mode, two languages, and everything in Settings.

**Features a plan doesn't include** are locked for that company: the API refuses them (403, saying which plan has it), the sidebar shows a lock, and the page shows what it is with a **See plans** button. Nothing already made is lost by moving to a smaller plan: existing maintenance plans stay listed but stop creating jobs; forms already filled in stay on their jobs with their PDFs; costs, pay rates and planned routes stay saved, out of view. A smaller plan must still fit the team (technicians plus open invitations) and the files, or checkout says what to change. Companies created before plans existed have no limits and every feature.

**Trials.** Every new company starts with a 14-day free trial of the plan it chose; no card is needed. Managers see the days left in a banner on every page, and get a reminder (in the app and by email) three days before it ends.

**Renewals.** Paying saves the card or wallet with the payment provider (the app stores only the provider's token and "Visa •••• 4081"). A day before a paid period ends, the daily run (`flask --app run.py renew-plans`, or `/api/cron/daily`) charges it for the next period and emails a receipt. If the charge is declined, it's retried once a day (three tries in all), and the managers get a notification and an email. With no saved card, they're asked to pay under **Billing**.

**When payment fails or a plan is cancelled.** After an unpaid period ends, everything keeps working for 7 more days (the banner says until when). After that the company is limited like an ended trial: work in progress carries on (technicians finish jobs, customers sign), but creating jobs and inviting people waits until a plan is paid. Nothing is deleted. **Cancel renewal** on Billing stops renewals; the plan then ends with its paid period, without the 7 days. **Turn renewal back on** undoes it before then.

### Payment providers

Payment goes through a provider set by `BILLING_PROVIDER`, behind one interface in `backend/app/services/billing.py` (start a checkout, charge the saved card, confirm a checkout, read webhooks). Whatever a provider reports becomes a "paid", "failed", "cancelled" or "plan changed" event, handled the same way for every provider, and each webhook event counts once however often it's resent.

- **`test`** (the default in development) shows the app's own checkout page with test cards: one that pays, **Try a declined card**, and **Pay with a card that will decline at renewal**. On Billing, **Renew now (test)** charges the saved test card straight away, to try a renewal (or a failed one) without waiting a month. No real money is taken, and the server refuses to start with it in production.
- **`paystack`**: [Paystack](https://paystack.com), for cards and M-Pesa in Kenyan shillings. **Test keys only**: the server refuses to start with a live key (`sk_live_...`) until live payments are deliberately switched on.
- **`none`** (the default in production) turns online payment off, so companies can only start free trials.

To try Paystack in test mode:

1. Create a Paystack account. Test mode works at once; live payments need Paystack to approve your business, so check that it accepts businesses in your country (it lists Kenya among its countries).
2. In the Paystack dashboard, **Settings → API Keys & Webhooks**: copy the **test secret key** into `PAYSTACK_SECRET_KEY`, and set `BILLING_PROVIDER=paystack`.
3. Set the **test webhook URL** to `https://<your API>/api/billing/webhooks/paystack`. Paystack signs each webhook with your secret key; the app refuses any that isn't signed. Locally, Paystack can't reach `localhost`: payments still complete when the manager comes back from Paystack's page (the app asks Paystack how it went), but renewals declined after the fact need the webhook.
4. Pay from **Billing** with one of Paystack's [test cards](https://paystack.com/docs/payments/test-payments/) or test mobile money numbers.

Before switching to live payments: confirm Paystack (or another provider) accepts your business, agree the fees, and **ask an accountant about VAT and receipts** for selling subscriptions in Kenya. The app's receipts are payment confirmations, not tax invoices. Another provider (Flutterwave, Paddle, Lemon Squeezy...) plugs in by implementing the same four methods.

To try it locally with the test provider: open http://localhost:5173, choose a plan, and sign up with a new email. **Pay now and skip the trial** goes to the test checkout; **Try a declined card** shows what happens when a card fails.

## Offline mode and the installable app

Technicians can do their whole day with no signal; managers' and customers' screens stay online only and say "You're offline" when there's no connection.

**What works offline:** clocking in and out (with location sharing agreed), starting, pausing, resuming and completing jobs (with the customer's signature), time entries, parts, checklist ticks, the service summary, notes, filling in forms, photos and videos, and the position stamps that go with them.

**How it works:**

- While online, the technician's job list and the worksheet of every job assigned to them are kept on the phone, in a database of their own (IndexedDB) that is deleted when they sign out. Offline, screens show that copy with "Offline · last updated 10:42".
- Every change goes into a queue on the phone and shows at once, marked "waiting to sync". Online it's sent straight away; offline it waits. Changes are sent one at a time, oldest first, when the signal returns, when the app opens, and every 30 seconds while any are waiting. On Android, Chrome can also send them with the app closed (Background Sync); iPhones can't.
- Each change carries its own ID (`Idempotency-Key`) and the time it was made (`X-Client-Time`), corrected for a phone whose clock is wrong (measured against the server's clock while online). The server saves a change once however often it arrives, records the time it happened, and refuses times in the future (5 minutes of drift allowed) or older than 30 days. History lines made offline say "Done offline at 10:42, synced at 13:05".
- Photos and videos are shrunk and kept on the phone, then uploaded on a good connection (online, not 2G, data saver off; iPhones: whenever online), retrying with longer and longer waits, up to 15 minutes apart. The app asks the browser to keep its storage, and warns when the phone is nearly out of space.
- The sync sign shows "All synced", "Offline · 3 waiting", "Syncing 2 of 5…" or "1 needs attention". Tapping it lists what's waiting; a change the server refused shows why, with **Discard** (and, for a photo or video, **Save to phone** first).
- Signing out with changes waiting asks first ("3 changes haven't synced", **Sign out anyway**). If the session runs out while offline, the changes wait and are sent when the same person signs in again, never under someone else.

**When the job changed meanwhile:**

| What happened | Result |
| --- | --- |
| The job was reassigned or cancelled | Work from before (time, photos, notes, parts, ticks) is kept; anything after it, and any start, pause or completion, is refused with what happened ("Reassigned to Amina at 11:05"). |
| The same item was changed in two places (summary, time entry, tick) | The most recent change, by when it was made, wins; the other version goes into the job's history. |
| A part was removed twice | Adds are always kept; removing a part that's already gone does nothing. |
| Clocked in or out on another phone too | Treated as already done. |
| A status change or clock-in dated before the job's or shift's last update | Refused: it would be out of order. |
| Completing was refused | The list says exactly what's missing. |

**Limits:** iPhones delete the data of sites that haven't been opened for 7 days, unless the app was added to the Home Screen; a phone whose clock is changed while it's offline can shift the times of its changes; the first sign-in (with its two-step code), the team map and its tiles, and photos already on the server need a connection. The time a change was made comes from the phone, so the server can't tell a wrong clock from a deliberately backdated one: beyond refusing future times and times more than 30 days back, it trusts the phone, and the history line shows both times ("Done offline at 10:42, synced at 13:05") for a manager to question.

**The installable app:** a production build (`npm run build`) adds the web app manifest, icons and a service worker (`src/sw.ts`) that keeps the app's own files so it opens with no signal. It never keeps API data. Android shows an **Install app** button on the technician's dashboard; iPhones show the steps (Share, then Add to Home Screen). When a new version is deployed, a bar offers **Reload**; nothing reloads on its own, so nobody loses a half-filled form.

To try it on a computer: `npm run build && npm run preview` (with the backend running), open http://localhost:4173 in Chrome, sign in as a technician, then turn the network off in DevTools (Network → Offline) and keep working. The development server (`npm run dev`) has offline mode too, but no service worker, so it can't be reloaded while offline.

### Job alerts on phones

A technician turns them on, per phone: the card on their home screen, or **Settings → Job alerts**. The phone then shows an alert for a new or cancelled job, being added to or taken off a crew, and a planned route, even with the app closed. Nothing to set up and nothing to pay: the browser makers (Google, Apple, Mozilla, Microsoft) deliver them, and the site's key is made from `SECRET_KEY`.

- **iPhone:** iOS 16.4 or later, and only in the app added to the Home Screen.
- **They stop** when the technician turns them off, signs out, or is removed, or when someone who isn't a technician signs in on that phone. A password change made elsewhere stops them until the technician opens the app and signs in again.
- **Not guaranteed:** a phone that is off for more than 24 hours misses the alert, and some phones hold alerts back to save battery. The app's own notifications always have it.

## Deploying

The app ships as one Docker image (`Dockerfile`): the web app is built into it and Flask serves it on the same site as the API, so the secure session cookies work without any extra setup. Gunicorn runs it (`backend/gunicorn.conf.py`). The image runs on any host that runs containers. The repository includes a ready setup for one of them: [Render](https://render.com).

### Which host

| | Render (the default here) | Railway | Fly.io |
| --- | --- | --- | --- |
| Setup in this repository | `render.yaml`: the app, its database and the daily run, in one step | Build from the `Dockerfile`; add Postgres and a cron job by hand | Build from the `Dockerfile`; Postgres and the scheduled run by hand |
| Billing | A fixed price per service | By usage, per second | By usage |
| Nearest region to Kenya | Frankfurt | Europe (Amsterdam) | Johannesburg or Frankfurt |

Render is the default because one file sets up everything, the price is fixed, and it has the parts the app needs: Postgres with its own backups, a lasting disk for uploads, a step that runs migrations before a new version goes live, health checks and scheduled jobs. None of the three has a region in East Africa: from Nairobi, expect roughly 150–200 ms per request to Frankfurt. That is fine for this app. On another host, the same image needs `DATABASE_URL`, the variables in the Render settings below, `flask --app run.py db upgrade` before each version (or `MIGRATE_ON_START=1`, the default, which runs it as the app starts), and the [daily run](#daily-clean-up).

### What Render costs

Approximate, in US dollars a month, before tax. Prices change, so check [render.com/pricing](https://render.com/pricing) before you rely on them:

| Part | Plan in `render.yaml` | About |
| --- | --- | --- |
| The app | Starter web service (0.5 CPU, 512 MB) | $7 |
| Postgres | Basic-256mb, plus storage at about $0.30 a GB | $6–7 |
| Disk for photos and videos | 5 GB at about $0.25 a GB | $1.25 |
| Daily run | Starter cron job: a minimum of $1, plus the minute or so it runs | about $1 |
| Workspace | Hobby | $0 |
| **Total** | | **about $15 a month** (about KSh 2,000) |

Free Render services can't be used: a free web service has no disk and no pre-deploy step and goes to sleep, and a free database is deleted after 30 days. As the business grows: Postgres Basic-1gb (about $19), the Standard web service (about $25, 2 GB), and moving uploads to a bucket (Cloudflare R2's first 10 GB are free) before running more than one copy of the app.

### Deploying to Render

1. Push this repository to GitHub (already done if you're reading this there).
2. In Render: **New → Blueprint**, pick the repository, and **Apply**. It reads `render.yaml` and creates:
   - **mechanicpro-db**: Postgres 16 in Frankfurt.
   - **mechanicpro**: the app, from the `Dockerfile`, with a 5 GB disk at `/var/data` for uploads. Before each new version goes live, it runs the database migrations; if they fail, the old version keeps running.
   - **mechanicpro-daily**: the daily run, at 03:30 UTC (06:30 in Nairobi).
   - **mechanicpro-settings**: the shared settings, with `SECRET_KEY`, `JWT_SECRET_KEY` and `CRON_SECRET` generated by Render. You never type or see them.
3. When it asks for `APP_URL` (for the daily run): the app's address, `https://mechanicpro.onrender.com`. If Render had to give the app another name, copy the address from the app's page and correct `APP_URL` on **mechanicpro-daily → Environment**. `SENTRY_DSN` can stay empty (see [Errors, logs and the health check](#errors-logs-and-the-health-check)).
4. Wait for the first deploy (about 5–10 minutes), then open the address. `/api/health` should answer `{"status": "ok", "database": "ok", ...}`.
5. Try it: **Try the demo**, or sign up a company. On **mechanicpro-daily**, **Trigger Run** to check the daily run; its log shows what it did.

Every push to the default branch deploys again (Render's **Auto-Deploy**). If the migrations fail, the new version never goes live and the running one carries on. Because the app has a disk, Render stops the running version before starting the new one, so **each deploy has a short downtime** (usually under a minute); phones keep working offline through it. Once uploads are in a bucket (`STORAGE_BACKEND=s3`) the disk can be removed, and deploys then switch over with no downtime.

### Staging first, production when you're ready

The blueprint starts the app as **`APP_ENV=staging`**: production's security (real secrets, `https`, secure cookies, two-step sign-in for everyone, the security headers), but no keys needed for anything else:

| | Staging | Production |
| --- | --- | --- |
| Email | Written to the app's log on Render, not sent | Sent through your email provider (required) |
| Payments | The test checkout and test cards (`BILLING_PROVIDER=test`) | `none` (free trials only) until you set a provider |
| Maps and drive times | Straight-line estimates without `ROUTING_API_KEY` | The same |
| Address | `https://mechanicpro.onrender.com` | Your own domain |

Staging is for you and people you invite to try it, **not for real customers**: anyone can "pay" with a test card there, and emails (with their sign-in, reset and invitation links) only appear in the log, so anyone who can read the log can use those links. To invite a technician in staging, copy the invitation link from the app's log (**Logs** on the service, search "Email not sent").

To switch to production, on the **mechanicpro-settings** group (or the service's **Environment**), then **Save, rebuild and deploy**:

1. **Your domain** (optional but recommended): on the app's **Settings → Custom Domains**, add `app.yourdomain.com`, and add the DNS record Render shows at your domain's registrar. Render issues the `https` certificate itself. Then set `APP_URL=https://app.yourdomain.com` and `CORS_ORIGINS=https://app.yourdomain.com`, and the same `APP_URL` on **mechanicpro-daily**.
2. **Email**: `EMAIL_FROM`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` (see [Email](#email)). The app refuses to start in production without them.
3. **Payments**, when they're ready: `BILLING_PROVIDER=paystack` and `PAYSTACK_SECRET_KEY` (test keys only for now; see [Plans and payments](#plans-and-payments)). Without them, production offers free trials only.
4. **Drive times** (optional): `ROUTING_API_KEY`, a free OpenRouteService key.
5. **Error reports** (optional): `SENTRY_DSN`.
6. `APP_ENV=production`.
7. Before taking real customers, go through [LAUNCH_CHECKLIST.md](LAUNCH_CHECKLIST.md).

`SECRET_KEY` also encrypts the two-step sign-in keys: never change it once people have set up their phones (Render keeps the generated value; don't regenerate it).

### How many people it can carry

Measured on 26 December 2026 on a local copy, with processor and memory capped to Render's plan sizes: 20 companies, 30,000 jobs, and each person's screen refreshing on the app's own timers (30 and 60 seconds). These are read requests only: no photo uploads, no phones on slow networks, and Render's processors may be slower or faster. Treat them as a guide, not a promise.

| App | Database | `WEB_CONCURRENCY` | People with the app open at once | Half of answers within | 95% within |
| --- | --- | --- | --- | --- | --- |
| 0.5 CPU, 512 MB (the blueprint) | 0.1 CPU, 256 MB (the blueprint) | 2 | **100** | 0.02 s | 0.5 s |
| The same | The same | 2 | 200 | 0.3 s | 1.1 s |
| The same | The same | 2 | 300: **too many** | 4 s | 11 s |
| 1 CPU, 2 GB | 0.5 CPU, 1 GB | 4 | **500** | 0.03 s | 0.3 s |
| 2 CPU, 4 GB | 1 CPU, 4 GB | 6 | **1,000** | 0.02 s | 0.15 s |

The blueprint's sizes are enough for a pilot. The database runs out first: when screens turn slow, look at its CPU on Render, and move the app and the database up together. More than one copy of the app needs `STORAGE_BACKEND=s3` first (a Render service with a disk can't have two).

### Rolling back

On the app's **Events**, pick an earlier deploy and **Rollback**. Migrations are not undone: they're written to work with the version before them (new columns are optional), so going back one version is safe. To undo a migration itself, run `flask --app run.py db downgrade` from the service's **Shell** first.

## Backups and the restore test

There are two kinds of backups:

1. **Render's own.** Paid Render databases keep point-in-time recovery (the last 3 days on the Hobby workspace, 7 on Professional): **mechanicpro-db → Recovery** restores into a new database. This covers mistakes in the app.
2. **A nightly copy outside Render**, in case the database or the Render account itself is lost: `.github/workflows/backup.yml` runs `backend/scripts/backup.py` (pg_dump) every night at 03:15 Nairobi time and keeps 30 days of copies in an S3-compatible bucket. **Every week, `.github/workflows/restore-test.yml` restores the newest copy** into an empty Postgres, checks the schema is at the latest migration and every table is there, and prints the row counts. A failed restore test means the backups can't be trusted: fix it before anything else.

Both are off (they say so and stop) until these repository secrets are set, under GitHub **Settings → Secrets and variables → Actions**:

| Secret | What |
| --- | --- |
| `BACKUP_DATABASE_URL` | The database's **External Database URL** from **mechanicpro-db → Connect**. GitHub's runners connect from changing addresses, so leave the database's **Access Control** open to all (the default; the password still protects it) |
| `BACKUP_BUCKET` | A private bucket only for backups (not the photos' bucket), e.g. on Cloudflare R2 |
| `BACKUP_ENDPOINT_URL` / `BACKUP_REGION` | As for [file storage](#file-storage): for R2, `https://<account-id>.r2.cloudflarestorage.com` and `auto` |
| `BACKUP_ACCESS_KEY_ID` / `BACKUP_SECRET_ACCESS_KEY` | A key for that bucket only |

Once uploads are in a bucket (`STORAGE_BACKEND=s3`), these copy the photos, videos and documents to the backup bucket each night too, under `files/`. A file deleted in the app is kept under `files-removed/` for `BACKUP_KEEP_DAYS`, then deleted:

| Secret | What |
| --- | --- |
| `PHOTOS_BUCKET` / `PHOTOS_ENDPOINT_URL` / `PHOTOS_REGION` | The app's own `S3_BUCKET`, `S3_ENDPOINT_URL` and `S3_REGION` |
| `PHOTOS_ACCESS_KEY_ID` / `PHOTOS_SECRET_ACCESS_KEY` | A **read-only** key for that bucket |

Then run **Actions → Backup → Run workflow**, and after it **Restore test → Run workflow**, and check both pass. `BACKUP_KEEP_DAYS` (default 30) sets how long copies are kept.

To restore for real: create a new database in Render, run `RESTORE_DATABASE_URL=<its URL> python scripts/restore_check.py` from `backend/` (it restores the newest copy and checks it; it refuses the live `DATABASE_URL`), then point the app's `DATABASE_URL` at it. While uploads are on the app's disk they are not in these copies: Render snapshots the disk daily (**Disks** on the app, **Restore**). Once they are in a bucket, the `PHOTOS_*` secrets above copy them, and to restore, copy everything under `files/` back into the app's bucket without that prefix.

Locally, with Postgres: `python scripts/backup.py` writes a copy to `backend/backups/` (or `BACKUP_DIR`; git ignores both `backups/` and `*.dump` files), and `RESTORE_DATABASE_URL=... python scripts/restore_check.py` restores it. `tests/test_deploy.py` does exactly this against `TEST_DATABASE_URL`. Both scripts use the Postgres tools of the database's own version when they're installed (`/usr/lib/postgresql/16/bin` on Debian and Ubuntu, from `postgresql-client-16`), because a newer `pg_restore` can't restore into Postgres 16.

## Errors, logs and the health check

- **Logs.** In production the app writes to standard output, which Render shows under **Logs**: each request (gunicorn), each error with its stack trace, and each email in staging. An unexpected error answers "Something went wrong" to the user and logs the request's method and path, never its body.
- **Error reports.** With `SENTRY_DSN` set (a free [Sentry](https://sentry.io) project: **Settings → Client Keys (DSN)**), every unexpected error is also sent to Sentry with its version, and Sentry emails you when a new one appears. A report has the stack trace and the request's method and address; not its cookies, its body, the visitor's IP address or the values the code was handling.
- **Health check.** `GET /api/health` answers `200 {"status": "ok", "database": "ok", "version": "<commit>"}`, or `503` with `"database": "unreachable"` when the database doesn't answer. Render checks it every few seconds, stops sending visitors to an app that fails it, and restarts it if it keeps failing. For an alert when the site is down, point a free uptime monitor (UptimeRobot, Better Stack...) at it.
- **Version.** `version` is the deployed commit (`RENDER_GIT_COMMIT`, or `GIT_SHA` elsewhere), so the health check and error reports say exactly which code is running.

## Before launch

[LAUNCH_CHECKLIST.md](LAUNCH_CHECKLIST.md) lists everything to check before taking real customers: keys, domain, email, payments, legal text, backups, monitoring and the map tiles. In short:

- Never run `seed.py` in production. The demo company for **Try the demo** is created by the app itself, a fresh copy for each visitor, and the daily run deletes copies after 24 hours.
- Replace the placeholder `backend/legal/privacy.md` and `backend/legal/terms.md` with your own, reviewed text.
- The maps come from OpenFreeMap: free, business use allowed, no promise to stay up (see [Maps](#maps)).
- Move uploads to a bucket (`STORAGE_BACKEND=s3`, see [File storage](#file-storage)) before running more than one copy of the app.
- Never commit `.env` files; set the variables in your host's settings.
