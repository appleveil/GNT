# LPC Cashier / Player Payment Tracking — Project Plan

The living roadmap for this project. `CONCEPT.md`/`SCHEMA.md` are the domain reference (what the system does and why); this file is the execution tracker (what's built vs. what's next). Update the checkboxes here at the end of each work session — same discipline already applied to CONCEPT.md's dated "Built" sections.

Written 2026-09-14, from a direct audit of the repo (test run, `git log`, file/route inventory) — not from memory.

---

## 1. Completed

### Backend (Django + DRF + JWT — `backend/`)

- [x] `af1a283` Import concept brief, scope decisions, schema plan (`CONCEPT.md`/`SCHEMA.md`)
- [x] `21b287e` Scaffold Django apps: `accounts`, `gaming`, `payments`, per `SCHEMA.md`
- [x] `bc78645` Ledger selectors + authorization services (master-ledger pattern — all "ledgers" are queries over `Transaction`, nothing else stored)
- [x] `b3109df` DRF API layer + JWT auth
- [x] `50fbec4` Closed-game-day guard enforced server-side
- [x] `ed37258` Paystack webhook handler (signature verification, `charge.success`/`transfer.*` events)
- [x] `6de8326` `seed_demo_data` management command
- [x] `f3772e7` Owner PIN auth (distinct from login password), `chips_variance` (off-site/excess chips as a computed close-time figure, not a manual entry), chips-limit enforcement, Cashier balance-visibility split (never shows a negative lifetime balance)
- [x] `877c7c5` + `cff89f1` Real Paystack integration: one club-wide integration, Customer+DVA provisioning model (corrected from the original per-player-integration idea), real Transfer-API payouts with `TRANSFER_FAILED` state
- [x] `c0da822` Game-day seating (`GameDayPlayer` — "seated at tonight's table," a real new concept, not derivable from `Transaction` rows alone), case-insensitive login, payout hard-capped at the player's actual tonight's winnings, Cashier's Floor-Manager/Owner picker endpoints
- [x] `7d4f055` Paystack bank-list + account-number-resolve endpoints (`GET /api/payments/banks/`, `GET /api/payments/resolve-account/`)
- [x] `66b024a` Fixed a real balance bug: `game_day_ledger`'s club-wide running balance was being read as an individual player's own balance; added the correctly per-player-partitioned `game_day_activity_feed` selector + `GET /api/game-days/{id}/activity/`
- [x] View Player nav / Leave Table / active-seat cap of 9 (`GameDayPlayer.left_at`, `TableFullError`, `POST /game-days/{id}/players/{id}/leave/`) — see Phase A below
- [x] Staff password reset (`POST /api/staff-users/{id}/reset-password/`, `StaffPasswordResetSerializer`) — a real gap closed for Phase C, see below

**109/109 tests passing** (this line updated 2026-09-14 alongside Phase C; the individual phase entries below carry the count at the time each was done).

### Frontend — Cashier (Vue 3 + Vite + Pinia — `frontend/`)

- [x] `f728bc0` Scaffold (Vite/Pinia/vue-router/axios, JWT-claim-decoding auth store, tokens.css design system — "Ledger Slate," built fresh via the `design` skill, not ported from anywhere), Login, Players list, Open/Close Game-Day
- [x] `c6103c3` Player Detail (game-day-scoped balance, Gaming Account/DVA status, bank accounts, Pay Out Balance) — found and fixed a real backend bug along the way (default-bank-account `IntegrityError`)
- [x] `7d4f055` + `ae19342` Bank-account picker: type-to-filter combobox over real Paystack banks, live account-number resolve ("is this you?" confirmation)
- [x] `9d2e40e` The real Active Game-Day working screen: general entries (Rake/Tip), per-player action grid (Issue Chips, Chips In, Cash/POS/Transfer payments, Payout), type-to-filter player picker + recent pills, `TransactionEntryModal` for all 7 Cashier-facing transaction types, Floor-Manager-only PIN mode (`useAuthorizerConfirm`'s `fm-only` mode) for physical counts
- [x] `08480ec` Fixed a real crash: blank screen on login (temporal-dead-zone bug in `ActiveGameDayView`'s setup order)
- [x] `66b024a` Frontend half of the per-player-balance fix above — the activity feed now calls `/activity/`, not `/ledger/`

**No Owner or Platform Administrator frontend exists yet.** Accountant's frontend is Phase B, below (`meta.roles` is now wired and used).

---

## 2. Remaining work, in execution order

### Phase A — Round out Cashier v1
- [x] Void-entry UI — `VoidEntryModal.vue`, wired into the Active Game-Day activity feed's per-row trigger, `canVoid.js` mirroring the backend's own eligibility rule. Surfaced and fixed a real backend bug along the way: voided rows were being filtered out of every ledger listing entirely rather than staying visible-but-struck-through as designed.
- [x] **Player Game-Day History view** — built as a "Tonight's activity" section on `PlayerDetailView` (not a separate route): this player's own transaction list for tonight only, via `GET /api/game-days/{id}/players/{player_pk}/ledger/`, with the same void action available inline.
- [x] Payout status/history — "Payouts this game-day" list added to `PlayerDetailView`'s payout section (replaces the old single inline confirmation banner), status-badged, reusing the same ledger fetch as the history section above (filtered to `type === 'PAYOUT'`).
- [x] Dedicated (club-wide) Game-Day Ledger view — replaced the placeholder stub at `views/game-day/GameDayLedgerView.vue`; header stats reuse the close-preview endpoint while OPEN (Rake shown as "pending — at close" per the hi-fi, even though a partial live figure technically exists) and the frozen `GameDaySummary` once CLOSED. Reachable via a new "Full Ledger →" link on the Active Game-Day screen (this route had no nav entry point at all before — a true orphan). Same void wiring as the other two ledger surfaces.
- [x] Toasts — `useToast.js`/`AppToast.vue`, mounted once in `App.vue`; used for void-success feedback so far
- [x] Polish pass: audited every `api.*()` call for missing error handling — found and fixed two real silent-failure gaps (`PlayerDetailView.onSetDefault`, `PlayerFormView`'s roster fetch) plus the root cause underneath both, `gameDay.fetchCurrent()` had no `catch` at all (every caller across the app was exposed); reviewed CSS for tablet/narrow-viewport overflow risk and fixed one real gap (`LoginView`'s card had no `max-width`/page padding fallback below 480px)
- [x] **UX simplification, per user feedback (2026-09-14)**: removed the Players list page and the bottom nav entirely — a Cashier has exactly one screen now. `PlayersListView.vue`/`PlayerFormView.vue` deleted; `/players` and `/players/new` routes gone (`/players/:id` stays, still reachable via Payout). New `AddPlayerModal.vue` (bottom sheet, opened from Game Day) replaces the routed add-player page: defaults to the **Existing** tab (not New), and existing-player selection is now **multi-select** — pick several returning players and seat them all in one submit (`Promise.allSettled`, so one failure doesn't lose the others), with the roster filtered to exclude anyone already seated tonight (a real gap the old page had). New-player mode is still exactly one at a time. The Active Game-Day screen's search-to-pick combobox is gone too — every seated player shows as a pill immediately (`flex-wrap`, not horizontal scroll, so up to ~10 stay glanceable at once); tapping one selects it.
- [x] **"View Player" + "Leave the table" + a real active-seat cap (2026-09-14)**: closes the navigation gap above (Payout was the only door to `PlayerDetailView`'s already-built "Tonight's activity"/payout-history sections) and delivers the "leave the table" mechanism deferred in the entry above, now with the cap it was originally deferred over. `GameDayPlayer.left_at` (nullable) added; `gaming.services.seat_player` enforces `MAX_ACTIVE_PLAYERS_PER_GAME_DAY = 9` (active = `left_at IS NULL`) — new player *registration* always succeeds, only *seating* is capped, via a new `TableFullError` the view catches to return `registered_not_seated`/`player_id`. `_ensure_seated` revives a departed player (clears `left_at`) on any re-seat or recorded transaction — deliberately permissive there, unlike the explicit seat action. New `POST /game-days/{id}/players/{id}/leave/`. Frontend: the action grid's 8th button is context-aware ("Leave Table" ↔ "Return to Table"); leaving asks whether chips are being returned first — **No** marks them left directly, **Yes** opens the normal `CHIPS_IN` sheet and *that* save is what marks them left, chained in `ActiveGameDayView` with no changes to `TransactionEntryModal`. Departed players stay in the pills row (recolored, "left" tag, still tappable) rather than disappearing, plus an "N active · M left tonight" count line. `AddPlayerModal` shows an inline "table is full" notice and disables existing-player selection (never new-player registration) at the cap. 11 new backend tests (106/106 passing); verified live end-to-end against the dev DB (filled to 9 active, confirmed the 10th fails with the right response shape, chained a real chips-in-then-leave, confirmed the freed slot let the earlier failed registration get seated).

**Phase A is done.**

### Phase B — Accountant frontend
- [x] **New, distinct style guide (2026-09-14)** — built via the `design` skill (canvas: https://claude.ai/code/artifact/4abda5dc-bbf5-486b-8745-e6ac14293695), extracted into `accountant-tokens.css`: same variable vocabulary and type family as Cashier's "Ledger Slate" (IBM Plex Sans/Mono), distinct warm-neutral/navy palette, tighter radii (6/8px), desktop-sized controls (40px vs Cashier's touch-first 56/72px). Scoped under a `.theme-accountant` class rather than `:root` — `AppShell.vue`'s root element wears it for any non-Cashier role, so every shared component (`common.css`'s `.btn`/`.badge`/`.card`/`.money`, `AppToast`) re-themes automatically with zero per-component changes. `cashier-common.css` renamed to `common.css` (generic utility classes, not Cashier-specific).
- [x] **Dashboard** (`DashboardView.vue`, `/dashboard`) — four stat cards from `GET /api/dashboard/` (outstanding from/to players, debtor count, outstanding chips), quick links to Outstanding and Game Days.
- [x] **Game-day history/detail** (`GameDaysListView.vue` + `GameDayDetailView.vue`, `/game-days` + `/game-days/:id`) — read-only, no void action. Detail reuses the same data sources as Cashier's `GameDayLedgerView.vue` (close-preview while OPEN, frozen `GameDaySummary` while CLOSED, the club-wide `/ledger/` feed), plus a seated-players list linking into Roster.
- [x] **Player list + per-player detail incl. any game-day's ledger, and the Outstanding ledger** (`RosterListView.vue` + `RosterDetailView.vue`, `/roster` + `/roster/:id` — not `/players`, which Cashier's live-view route already owns). Roster detail's "any game-day" picker needed no new backend endpoint: confirmed by reading `gaming/selectors.py`'s `player_game_day_ledger` directly that `GET /game-days/{id}/players/{player_pk}/ledger/` is a plain queryset filter — 200 + `[]` for a game-day the player wasn't part of, not a 404 — so the picker just offers every game-day and shows an empty state.
- [x] **Role-based route guarding wired up** — the five new routes above carry `meta: { roles: ['ACCOUNTANT', 'OWNER'] }` (Owner included now since Phase C's plan is "everything in Accountant's dashboard, plus…"). Existing Cashier routes deliberately left unrestricted — Owner has no dedicated operational UI until Phase C, so still needs `/game-day` etc. reachable. Landing/redirect made role-aware in five places (root redirect, catch-all, login-guard bounce, role-rejection fallback, `LoginView`'s post-login push) via a shared `homeRouteFor(role)` helper: CASHIER → `/game-day`, ACCOUNTANT/OWNER → `/dashboard`. `AppShell.vue`'s `tabs` computed now returns the 4-tab back-office nav for those roles; brand text and `AppToast`'s bottom offset made role-aware too.
- No backend changes — a pre-implementation audit found every endpoint this phase needed already existed and was already correctly permissioned (`GET /api/dashboard/`, `/api/outstanding/`, `/api/game-days/`, `/api/game-days/{id}/ledger/`, `/api/game-days/{id}/players/`, `/api/game-days/{id}/players/{player_pk}/ledger/`, `/api/players/`). Verified live against the dev DB as `accountant1`: all six new views' data sources confirmed by direct curl (including the game-day-picker empty-state case above); `npm run build` clean.

**Phase B is done.**

### Phase C — Owner frontend
- [x] **Everything in Accountant's dashboard, plus the real Main-account balance (2026-09-14)** — `DashboardView.vue` (Phase B's, extended not duplicated) shows a 5th stat card for `main_account_balance`, already present in `GET /api/dashboard/`'s response only for OWNER — no backend change.
- [x] **Staff management** — new `AdminView.vue` (`/admin`, Owner-only). Create/deactivate reuse `StaffUserViewSet` as-is (`PATCH {is_active}`). Reset password needed a real backend gap closed: `StaffUserSerializer` (used for update) had no `password` field at all — there was no way to change an existing user's password via the API. Added `POST /api/staff-users/{id}/reset-password/` (new `StaffPasswordResetSerializer`, `IsOwner` inherited from the viewset), 3 new backend tests.
- [x] **Floor Manager management** — same `AdminView.vue` page, second section. Create/deactivate/PIN-reset all reuse `FloorManagerViewSet` as-is (PIN reset is just `PATCH {pin}`, already supported, no backend change).
- [x] **Chips-limit setting per player** — `RosterDetailView.vue` (Phase B's, extended), the Chips Limit stat card becomes inline-editable for Owner, `PATCH /api/players/{id}/ {chips_limit}` — already Owner-gated server-side (`PlayerSerializer.validate_chips_limit`), no backend change.
- [x] **Deal / write-off entry** — same `RosterDetailView.vue`, a small form (type/amount/reason) posting `POST /api/transactions/` with `game_day` omitted, so the new row lands directly in that player's Outstanding section already on the page.
- [x] **Payout approval queue** — new `PayoutsView.vue` (`/payouts`, Owner-only): Pending section (client-filtered `PENDING_APPROVAL`/`TRANSFER_FAILED`, since `TransactionViewSet` has no server-side filter — accepted trade-off at this club's scale) with an Approve/Retry button, plus recent history for context.
- [x] **FX rate setting** — same `AdminView.vue`, third section: standing rate per currency (computed client-side from `GET /api/conversion-rates/`) plus a set-rate form with an optional per-game-day override, posting to `set_rate`. Confirmed live via curl that the Owner-login bypass applies here too (same `_resolve_owner_or_floor_manager` helper as Open Game-Day) — no PIN needed.
- [x] **Open Game-Day trigger from Owner's own login** — `DashboardView.vue`: when no game-day is open, a direct "Open Game-Day #N" button posts straight to `/api/game-days/open/` with just `{number}` (computed the same way as `ActiveGameDayView.vue`'s `nextGameDayNumber()`) — no `AuthorizerConfirmModal` picker/PIN step at all, since that modal exists for a *Cashier's* device, not the Owner's own already-authenticated session.
- [x] **Post-close corrections/amendments** — scoped to what's actually built: confirmed there is no backend mechanism beyond `void_transaction` for touching a closed game-day (no edit-in-place, no reopen — CONCEPT.md's own last line is "How to reverse mistakes? Do this later"). `void_transaction` already lets an Owner void any transaction, any time, regardless of game-day status; that capability is now surfaced in the UI via a void trigger (reusing `VoidEntryModal.vue`, `canVoid.js`) on `GameDayDetailView.vue` and `OutstandingView.vue`, visible only for Owner. Backend already had a passing test for this exact scenario (`test_only_owner_can_void_after_close`) — confirmed rather than assumed before building on it.
- 3 new backend tests (109/109 passing). `npm run build` clean. Verified live against the dev DB as `owner1`: chips-limit set/clear, a real Deal transaction recorded and confirmed in Outstanding, FX rate set with no PIN, staff password reset and reverted, Floor Manager PIN reset — all via a disposable throwaway Floor Manager/test transaction so no real staff/player data was touched, cleaned up afterward. The Payout queue and post-close void were verified by reading the exact code paths plus existing passing backend tests, not exercised live against real pending/closed data, to avoid triggering a real Paystack transfer or altering the user's actual historical records during verification.

**Phase C is done.**

### Refinements (2026-09-15) — user-reported fixes against Phases A–C
- [x] **"Chips In" renamed to "Return Chips"** everywhere (the constant, plus `ActiveGameDayView.vue`'s action-grid button, which hardcoded its own label rather than reading the constant).
- [x] **Live thousands-separator formatting** on every amount-magnitude text input, not just displays (which already had it via a `toLocaleString()` `N()` helper everywhere, audited): `TransactionEntryModal.vue`'s amount field, `RosterDetailView.vue`'s chips-limit and Deal-amount fields. New `src/utils/amountInput.js` (`formatAmountForDisplay`/`parseAmountInput`) keeps the underlying stored value a plain numeric string — only the `<input>`'s displayed text gets commas.
- [x] **"Return to Table" removed; a departed player returns ONLY by being issued chips (`CHIPS_OUT`)** — not any other transaction type, and never a bare re-add. `gaming/services.py`'s `_ensure_seated` unified: a `revive` param (default `False`) is the only thing that clears a departed player's `left_at`, passed `True` only from `record_transaction`'s `CHIPS_OUT` case; `initiate_payout` and every other transaction type record normally against a departed player without reviving them. `seat_player` no longer calls `_ensure_seated` for an already-seated-but-departed player at all — it raises a clear `InvalidStateError` instead. Creating a brand-new seat (never seated tonight, any transaction type) is capped exactly like a revival is — closes a sibling gap where `record_transaction`/`initiate_payout` could otherwise seat a 10th active player bypassing `seat_player`'s check entirely. `ActiveGameDayView.vue`'s 8th action-grid button only renders "Leave Table" for a still-active player now (no "Return to Table" branch); `AddPlayerModal.vue`'s existing-player list now excludes anyone seated tonight at all (active or departed), closing the side door that let a departed player be silently re-added with zero chips involved. 5 new/replaced backend tests (115/115 passing).
- [x] **Deal recorded with a game-day selected lands in that game-day's ledger** (Cashier's and Accountant's), not Outstanding — `RecordTransactionSerializer` already accepted an optional `game_day` and `player_game_day_ledger`/`game_day_ledger` already included `PAYMENT_DEAL` rows once one was set; `RosterDetailView.vue`'s Deal/Write-off form was just always omitting it. **Superseded same day, see the correction below** — the manual `<select>`-of-every-game-day built here was wrong; kept as a record of the initial (incorrect) pass.
- [x] **Payout rejection** — `Transaction.Status.REJECTED` existed but nothing ever set it. New `gaming/services.py::reject_payout` reuses `void_transaction`'s own fields (`is_voided`/`voided_by`/`voided_at`/`void_reason`) rather than a parallel set — a rejected payout must drop out of every balance sum exactly like a voided one does (confirmed a real, separate need: a `PENDING_APPROVAL` payout already counts against the player's balance the moment it's created, since balance selectors filter only `is_voided`, never `status`). New `POST /api/transactions/{id}/reject/` action; new `RejectPayoutModal.vue` wired into `PayoutsView.vue`'s Pending section next to Approve/Retry; "Recent history" now shows a "Declined" badge with the reason. 3 new backend tests.
- Confirmed already correct, no change needed: a Deal already positively affects balance (`PAYMENT_DEAL` is in `CREDIT_TYPES`); outside-game-day transactions already reach a player's overall balance (`player_balance` has no `game_day` filter).
- 115/115 backend tests passing (was 109). `npm run build` clean. Verified live against the dev DB via disposable throwaway players (created, exercised, then fully deleted via a Django shell script — the real 6-player game-day was untouched): return-to-table now raises instead of reviving; issuing chips to a departed player revives them and is blocked at the 9-active cap; a game-day-tied Deal appeared in that game-day's ledger and not in Outstanding; a payout was rejected and the player's balance correctly reverted.

### Correction (2026-09-15, same day) — Deal/write-off routing is automatic, not a manual pick from history
User feedback: a Deal isn't tied to any particular game-day by manual choice — it's implicitly tied to whichever game-day is open *at the moment it happens*. If one's open, the deal belongs to it (both that game-day's ledger and the master/lifetime ledger); if none is open, it's Outstanding-only (but still on the master ledger — unaffected either way, `player_balance` never filters by `game_day`). The one allowed exception: the Owner may retroactively attribute a deal to the game-day that **just ended** — entered a few minutes after close — but never to any older one.
- [x] **`RosterDetailView.vue`'s Deal/Write-off form** — removed the full-history `<select>`. Now: if a game-day is open right now, the deal is sent with that `game_day` automatically (shown as a read-only note, no choice offered); if none is open, a single checkbox offers "attach to Game-Day #N (just ended)" — only ever the most-recently-closed game-day, sourced from the same already-fetched `gameDays` list (newest-number-first, so `find(status === 'CLOSED')` is exactly "the last one"); left unchecked, it's Outstanding, same as before.
- [x] **Backend gap found and closed while live-verifying**: `gaming/services.py::_require_open_game_day` unconditionally rejected *any* transaction against a non-`OPEN` game-day — meaning the original manual-picker version (and any stale/direct API call) would have 400'd the moment a closed game-day was actually selected; this had only ever been exercised live against the currently-open one. Added a narrow, server-side-enforced exception: a `PAYMENT_DEAL`/`WRITE_OFF` (`DEAL_TYPES`) may target the single most-recently-closed `GameDay` (looked up by `-number`, not trusted from the client) — every other type, and any older closed game-day, is still rejected. `record_transaction` also now skips `_ensure_seated` entirely when the target game-day isn't `OPEN`, so a retroactive deal never re-seats/resurrects a player into a closed night's roster or trips its (no-longer-relevant) active-player cap.
- 7 new backend tests (`DealOnClosedGameDayTests`; 122/122 passing overall). `npm run build` clean. Verified live: a Deal against the real currently-open game-day auto-attaches and seats normally; a disposable player + service-layer calls against the real closed game-days confirmed the just-closed one is accepted (lands in its ledger, not Outstanding, no seat created) while an older closed one and a non-deal type against the just-closed one are both still rejected with a clear error — all via throwaway players, cleaned up after, real game-day rows (#1–#5) confirmed untouched.

### Ledgers: list rows → tabular "Ledger Grid" (2026-09-17)
User wanted every ledger feed changed from the two-line flex-row list
(colored dot, title+badge line, meta line, right-aligned amount+balance
stack) to a real table — one entry per row. Presented three concrete
directions with ASCII previews (Ledger Grid / Compact Scan / Statement
Style); **chosen: Ledger Grid** — Time · Type · Player · Amount · Balance ·
Status as real columns, a colored lane-stripe cell instead of a dot, sticky
header — applied everywhere, including Cashier's touch-first live screens.
- [x] New shared, presentational `components/shared/LedgerTable.vue` —
  collapses 7 near-duplicate row implementations into one `<table>`
  component (no API/store access; parents still fetch data and handle
  voiding exactly as before). Props: `rows`, `showPlayer`, `playerTo`
  (function, for `RouterLink` vs plain text), `dateFormat`
  (`'time'`/`'datetime'`), `voidable`, `canVoidFn`. Row height comes from
  the existing `--control-row-min` token, so Cashier's tables stay
  touch-sized and Accountant/Owner's stay desktop-dense automatically — no
  separate density prop needed.
- [x] Wired into all 7 locations: `GameDayLedgerView.vue`,
  `GameDayDetailView.vue`, `OutstandingView.vue`, `RosterDetailView.vue`
  (both its Outstanding and any-game-day panels), `ActiveGameDayView.vue`'s
  "Today's activity", `PlayerDetailView.vue`'s "Tonight's activity" — each
  view's old `.feed-row`/`.ledger-row`/`.activity-row` markup and its scoped
  CSS removed, replaced with `<LedgerTable>` plus a small per-row
  `player_name`-resolving computed. Left untouched (different row shapes):
  `OutstandingView.vue`'s "By player" balance summary, `PlayerDetailView.vue`'s
  "Payouts this game-day" mini-list, `PayoutsView.vue`, `AdminView.vue`.
- Backend untouched (pure display change) — 122/122 tests still passing.
  `npm run build` clean, noticeably smaller per-view bundles from the
  de-duplication (e.g. `RosterDetailView` 9.97kB → 8.35kB).

### Jumping from a Game-Day to a player now lands on that game-day's activity (2026-09-17)
Clicking a player from `GameDayDetailView.vue` (its ledger table or "Players
seated" panel) went to `/roster/:id`'s general/lifetime view, with the
"Any game-day's activity" panel defaulting to a blank picker — the Owner had
to manually reselect the very game-day they just came from.
- [x] Both player links in `GameDayDetailView.vue` now carry that game-day's
  id as a `?gameDay=<id>` query param instead of a bare path.
- [x] `RosterDetailView.vue`'s `load()` pre-sets `selectedGameDayId` from
  `route.query.gameDay` when present, firing the existing `watch` that
  already fetches/display's that game-day's ledger for this player — no new
  endpoint, reuses `GET /game-days/{id}/players/{playerId}/ledger/` exactly
  as the manual picker already did. A direct `/roster/:id` visit (no query
  param) is unchanged.
- Pure frontend routing change. `npm run build` clean.

### Chip variance flagging, payout sequencing, and a Main Account ledger page (2026-09-17)
Five related reconciliation-correctness items from the user. Investigated
each against the actual code before changing anything — two were already
built with only a display gap, two were real gaps, one was already correct
by design (confirmed, no change), and the last turned out to already exist
on the backend, just never wired to a screen.
- [x] **Chip deficit/excess flagging** — `GameDaySummary.chips_variance`
  (signed: out − in − rake − tips) was already computed and already shown
  in the close-confirmation dialog, but always labeled "Unreturned chips"
  regardless of sign. New `utils/chipsVariance.js` (`describeChipsVariance`)
  gives every screen the same sign-aware "Chips deficit" (positive, warn) /
  "Chips excess returned" (negative, informational) / "Chips balanced"
  (zero) treatment. Applied to `ActiveGameDayView.vue`'s close dialog (both
  tonight's variance and the club-wide `outstanding_chips_after_close`);
  added as a 5th stat (same "pending — at close" treatment as Rake while
  OPEN) to `GameDayLedgerView.vue` and `GameDayDetailView.vue`, which had
  the data already but never displayed `chips_in_total`/`chips_variance` at
  all; added a compact "Chips" column to `GameDaysListView.vue`'s history
  table so a problem night is visible while just scanning history.
- [x] **A payout requires the player to have left the table** —
  `gaming/services.py::initiate_payout` had no such check at all. Added one
  (the seat's `left_at` must be set), before the existing balance-cap check.
  `leave_table` itself is unchanged — leaving still doesn't trigger a
  payout, the two stay independent. Mirrored in `PlayerDetailView.vue`'s
  Payout button (disabled + explanatory note).
- [x] **A bank account is required before a payout can even be requested** —
  previously only discovered at Owner-approval time (`TRANSFER_FAILED`).
  Added an upfront check to `initiate_payout` (a default `PlayerBankAccount`
  must exist); kept the approval-time check too, as defense in depth for an
  account removed between request and approval. Mirrored in
  `PlayerDetailView.vue`'s Payout button/note.
- Confirmed correct, no change: balances are deliberately debited at
  payout-**request** time (not on transfer success) to prevent two pending
  requests from double-spending the same winnings; a failed transfer stays
  debited until an Owner retries or explicitly rejects it (which reverses
  it) — already correct and already re-surfaces in `PayoutsView.vue`'s
  Pending queue automatically.
- [x] **Main Account ledger page** — `GET /api/main-account/ledger/`
  (`gaming/views.py`'s `MainAccountLedgerView`, `IsOwner`-gated) already
  existed and already excluded every chip transaction (only DVA sweep-ins
  and payouts) — it simply had no frontend page. New Owner-only
  `views/owner/MainAccountLedgerView.vue` (reuses `LedgerTable.vue`),
  defaulting to `status === 'POSTED'` rows only with a "Show all statuses"
  toggle; new `/main-account` route + nav tab. Payout rows stay on the
  Game-Day ledger too (its `game_balance` total already includes them) —
  this is a second, focused view, not a replacement.
- 8 new/replaced backend tests (126/126 passing, was 122). `npm run build`
  clean. Verified live via a disposable throwaway player + game-day
  (deleted after): payout correctly blocked while seated, then blocked
  again with no bank account, then succeeds once both are satisfied;
  `chips_variance` sign confirmed on a deliberately unbalanced day. Real
  game-day history (#1–#6) confirmed untouched throughout.

### Numbered seats, free-seat visibility, and moving/swapping seats (2026-09-17)
Confirmed zero seat-position concept existed anywhere before this —
`GameDayPlayer` only ever tracked presence (`left_at` null/set),
`MAX_ACTIVE_PLAYERS_PER_GAME_DAY = 9` was a pure headcount cap.
- [x] `GameDayPlayer.seat_number` (nullable — unassigned until placed) +
  a partial unique constraint (`unique_active_seat_per_game_day`, only
  while `left_at IS NULL`) — leaving the table frees the seat number
  automatically, no extra code needed for that part.
- [x] `seat_player` gains an optional `seat_number`; new `move_seat`
  (handles both a plain move into a free seat and a swap with whoever's
  in the destination seat — nulls both rows first inside one atomic
  block, sidestepping the unique constraint portably); new
  `free_seat_numbers` selector; new `POST .../players/{id}/move-seat/`.
- [x] `ActiveGameDayView.vue`'s player pills are now seat-ordered 1–9,
  empty seats shown as their own pill (tapping one opens `AddPlayerModal`
  pre-targeted at that seat — now single-select when opened this way,
  still bulk multi-select from the generic "+ Add Player" button);
  players seated without a specific seat show under "Unassigned"; the
  action grid gains "Move Seat" (a small picker of every other seat,
  free ones move, occupied ones swap).
- 8 new backend tests (135/135 passing, was 127). `npm run build` clean.
  Verified live against the real dev DB (migration applied) via disposable
  throwaway players: seating into specific seats, a seat freeing on
  leave and being reused, and a same-game-day swap all confirmed correct;
  real game-day history untouched.

### Floor Manager becomes a real logged-in role, plus a Service Staff roster (2026-09-17)
Confirmed Floor Manager had zero login/account of its own before this —
CONCEPT.md was explicit ("not a role with its own account or interface"),
purely a name+PIN witness credential entered inline on whoever's device.
Per the user's decision, that changes: Floor Manager now ALSO gets a real
login, on top of (not instead of) that existing PIN — a Service Staff
roster (named people Service tips get attributed to) is the first thing
that login is for.
- [x] `StaffUser.Role.FLOOR_MANAGER` — a real login (username/password,
  JWT), migration, new `IsFloorManager`/`IsFloorManagerOrOwner`
  permissions. The existing `FloorManager` model (name + PIN) is
  unchanged — still looked up directly by `_resolve_floor_manager` for the
  inline physical-count witnessing, completely unaffected by a Floor
  Manager also having a login. New `FloorManager.staff_user` (nullable
  OneToOne) optionally links the two records for the same real person.
- [x] New `ServiceStaff` model (mirrors `FloorManager`'s shape minus the
  PIN — a named recipient, not a witness) + `ServiceStaffViewSet`
  (read: any staff; write: Floor Manager or Owner) + new
  `views/floor-manager/ServiceStaffView.vue` (copies `AdminView.vue`'s
  Floor-Managers-section list/toggle/create pattern) as the Floor
  Manager's own home screen/nav tab.
- [x] `AdminView.vue`'s existing "Staff accounts" role picker gains
  "Floor Manager" as a selectable role (creates the login); its separate
  "Floor Managers" section (the PIN-witness records) gains an optional
  "Link to login" dropdown, sourced from the staff list already fetched
  there — two sequential existing-endpoint calls, no new combined
  endpoint needed.
- `seed_demo_data.py` gains a demo `floormanager1` login, linked to the
  existing demo "Femi Floor" PIN record.
- 7 new backend tests (142/142 passing, was 135). `npm run build` clean.
  Verified live: migrated the real dev DB (additive, nullable columns
  only); a disposable throwaway Floor Manager login could log in via real
  HTTP, list/create Service Staff (200/201), and was correctly refused
  `/api/dashboard/` (403, not Accountant/Owner) — all cleaned up after,
  real staff/game-day data confirmed untouched.

### Dealer vs Service tip categorization (2026-09-17)
Final piece of the Floor-Manager/Service-Staff batch — the actual reason
that roster exists. Confirmed no chip/tip "category" concept existed
anywhere before this; `TIP` was always anonymous/aggregate with no
recipient field, and CONCEPT.md had already flagged this exact gap as
deliberately deferred ("Worker/Dealer as first-class user-types... will
likely require a schema change to Transaction.TIP").
- [x] `Transaction.TipCategory` (`DEALER`/`SERVICE`) + `tip_category` +
  `service_staff` (FK → `ServiceStaff`, `PROTECT` — a historical tip never
  loses who it was attributed to even if that person is later deactivated).
  Both fields are meaningful only for `type=TIP`; validated in
  `record_transaction` (a TIP requires a category; `SERVICE` requires an
  active recipient; `DEALER` must not have one) — same pattern as every
  other type-conditional field on this model.
- [x] `TransactionEntryModal.vue`'s Tip flow gains a Dealer/Service radio
  and, only for Service, a select of active Service Staff (fetched from
  the roster built in the previous entry) — everything else about
  recording a Tip (amount, FM-PIN confirmation) is unchanged. Dealer tips
  keep today's exact behavior: anonymous, aggregate, no recipient.
- No change to `tips_total`/`chips_variance` arithmetic — this is
  attribution layered on top of the existing sum, not a new figure.
- 9 new backend tests (151/151 passing, was 142). `npm run build` clean.
  Verified live against the real dev DB (migration applied) via a
  disposable throwaway game-day/Floor-Manager/Service-Staff record: a
  Dealer tip recorded with no recipient, a Service tip recorded with one,
  and a Service tip missing a recipient correctly rejected — all cleaned
  up after, real game-day history confirmed untouched.

### "Deals" backend — Fixed write-off cap, player-to-player Transfer, and Profit Split (2026-09-20)
New Owner-only "Deals" feature, backend-first per the approved plan (a
mobile Android/iOS app follows, starting with a visual mockup before any
app code — not part of this entry). Three deal types, all creating real
`Transaction` rows so they show up correctly in every existing ledger for
free (master-ledger pattern) — no reconciliation tooling needed, as usual.

- [x] **Fixed write-off** — reused the existing `WRITE_OFF` type (already
  Owner-gated) almost as-is; added the two things it was missing: a
  mandatory reason (`notes`), and a hard cap at the player's current
  lifetime outstanding balance so a write-off can only relieve debt, never
  push a player positive. `test_owner_can_record_write_off` (pre-existing)
  updated to give the player debt first and supply a reason, since both
  are now enforced.
- [x] **Transfer** — genuinely new: settles one player's debt using
  another's excess. Two linked `Transaction` rows (`DEAL_TRANSFER_OUT`/
  `DEAL_TRANSFER_IN`, `Transaction.linked_transaction` self-FK pointing at
  each other) created atomically via `record_deal_transfer`. Capped at the
  source's positive *lifetime* balance (same basis as the write-off cap);
  no cap on the destination side beyond that. Voiding either leg now voids
  its linked leg too (`void_transaction` extended) — otherwise one
  player's debit could be undone without undoing the other's matching
  credit. New endpoint `POST /api/deals/transfer/`.
- [x] **Profit Split** — the one genuinely new subsystem, no precedent
  anywhere in the schema before this. New `ProfitSplitArrangement` model
  (house stake %, per-period cap, reset cadence One-off/Daily/Weekly/
  Monthly, optional end date/max resets/max cumulative value — confirmed
  meaning: cumulative amount the *house has covered*). "How much covered so
  far" is never stored — always a live `SUM` over new `PROFIT_SPLIT_STAKE`
  Transaction rows FK'd to the arrangement (`selectors.profit_split_status`),
  matching this codebase's computed-not-stored balance philosophy. Reset
  periods are computed live from `created_at` + cadence + `now()` — no
  Celery job needed (Celery/Beat stay idle, as before), using `dateutil`
  for real calendar-month boundaries (added `python-dateutil` to
  `requirements.txt`; days/weeks are fixed-length, unambiguous without it).
  Wired into the one place it needed to touch existing logic:
  `record_transaction`'s `CHIPS_OUT` branch now splits a buy-in into a
  player-owed portion and a house-covered portion (capped by whatever's
  left of the current period's — and, if set, the lifetime max's —
  allowance) *before* the existing `chips_limit` check runs, since that
  limit caps the player's own debt, not the total chips issued.
  `PROFIT_SPLIT_STAKE` deliberately sits in neither `DEBIT_TYPES` nor
  `CREDIT_TYPES` — it never touches player_balance, by construction.
  **Scope decision, matching the concept doc's own wording**: only the
  stake/buy-in side is actually applied automatically. The payout-split
  fields (before/after buy-in basis, stake-ratio/custom-ratio/fixed+offset
  method) are captured as configuration only for now, not yet wired into
  `initiate_payout` — the concept doc itself says the Fixed method's
  off-set is "for now... only setting the off-set amount, not actually
  doing the maths for what goes to whom," and no worked example was given
  for the ratio methods either. Revisit once that math is actually wanted.
  New endpoints: `POST /api/deals/profit-split/` (create — auto-deactivates
  any previous active arrangement for that player), `GET
  /api/deals/profit-split/<player_id>/` (current arrangement + live
  figures), `POST /api/deals/profit-split/<id>/deactivate/`.
- All three: Owner-only at both the DRF permission layer (`IsOwner`) and
  explicitly in the service layer (`operator.role` check) — Transfer and
  Profit Split are standalone single-purpose actions with no other
  legitimate caller, same pattern as `approve_payout`/`reject_payout`.
- 36 new backend tests across the three units (4 + 11 + 21) — 187/187
  passing, was 151. Verified live against the real dev DB (all three migrations applied) via
  disposable throwaway players/game-days/arrangements — write-off cap,
  transfer cap/void-both-legs, and profit-split per-period/cumulative-cap/
  deactivation behavior all confirmed, then fully cleaned up; real game-day
  history confirmed untouched throughout.
- Next: a phone-frame HTML mockup of the mobile Deals screens (Ledger
  Slate tokens, no app code yet) for review, then the actual Android/iOS
  Expo app — see the approved plan.

### "Deals" mobile app — real Expo build, v1 kicked off (2026-09-20)
The HTML mockup above went through many rounds of feedback (sticky
search/filter headers with a scroll shadow, a bottom tab bar, ineligible
deal types greyed out, a redesigned Transfer layout, Stake/Payout as
separate opt-in section cards, a read-only Profit Split history detail
screen, required/optional field marking) before this started — see the
artifact history in that conversation for the full trail. Two real
architecture decisions were made along the way, both deliberate departures
from "wired into the Django API from day one":

- **Deal writes are local-only for now.** The Owner needs to start using
  Deals immediately, before the rest of the Owner app exists on mobile —
  waiting for a real sync/conflict-resolution layer risked exactly the
  "forgotten deal" problem this exists to prevent. Every Deal (Fixed,
  Transfer, Profit Split create/end) is saved to an on-device SQLite table
  and nothing else — no queue, no retry, no backend call at all on that
  path. **A manual reconciliation into the real system is expected later**,
  once the rest of the Owner app is ready; an **Export** action on History
  (CSV via the native share sheet) exists specifically to make that
  reconciliation less error-prone than transcribing off the phone screen.
- **Players/balances ARE read from the real backend**, cached locally and
  falling back to that cache on any failure (offline, expired session,
  server error) — the one exception to "no network calls," because the
  Deal-type picker's disabled states and every cap check are meaningless
  without real balances. Silent auth (no login screen in v1 — see the
  approved plan): a dedicated Owner login lives in a gitignored
  `src/api/config.ts` (`config.example.ts` checked in as the template),
  used only for `GET` requests. Flagged plainly in code comments as a
  security simplification acceptable only for a single trusted personal
  device — must become real per-user login before this is ever shared or
  distributed.
- Deferred to later, noted but not built: exporting/sharing a Deal
  **to WhatsApp specifically** to notify the player directly, possibly via
  a future player-facing app instead of (or alongside) WhatsApp.

Built: Expo (React Native + TypeScript) project at `mobile/`, SDK 57.
`src/theme/tokens.ts` — Ledger Slate's palette ported from the web app's
`oklch()` values to plain hex (computed via the standard OKLab conversion
matrices, not eyeballed). `src/db/` — the local `deals` log (one table,
JSON payload per kind — deliberately not fully normalized, so a new Deal
kind never needs a schema migration) plus the CSV export. `src/api/` — the
read-only players client with local caching. Navigation: a bottom-tab root
(Deals / History) matching the mockup, each a native-stack for its
drill-down flow. All seven screens built: Deals home (search, live
balances, "profit split active" tag), the deal-type picker (disabled
states), Fixed, Transfer (fixed-top/scroll-middle/fixed-bottom layout),
Profit Split (Stake/Payout opt-in toggles, an active arrangement's status
card + End action), History (filter chips + export), and the read-only
Profit Split detail screen.
- Verified: `tsc --noEmit` clean across the whole project; `expo export`
  succeeds for both iOS and Android bundle targets (1000+ modules each,
  no resolution/native-module errors); a real login against the running
  dev backend (`owner1`) confirmed working via curl before wiring the
  client to it.
- Not yet done: a real Android AVD/updated-Xcode simulator run (verified
  instead via Expo Go on a physical device — see the follow-up entry
  below), IBM Plex Sans/Mono bundled via `expo-font` (currently falls back
  to the system font), and the WhatsApp-export idea above.

### "Deals" mobile app — first real-device pass: networking, ledger effects, UX fixes (2026-09-20)
Getting it running in Expo Go on a physical phone surfaced one infra gap,
then a batch of real usability feedback once players were visible.

- [x] **Django dev server unreachable from the phone** — was bound to
  `127.0.0.1:8000` (meaningless from any device but the Mac itself).
  Restarted bound to `0.0.0.0:8000`; added the Mac's LAN IP to
  `ALLOWED_HOSTS` (`backend/lpc_backend/settings/local.py`); pointed
  `mobile/src/api/config.ts`'s `API_BASE_URL` at that LAN IP. Noted in
  code comments that the IP can change if Wi-Fi reconnects.
- [x] **Local balance overlay** — since Deal writes are local-only (no
  backend call), the cached backend balance alone would drift stale the
  moment a Deal is saved. New `src/db/effectiveBalance.ts` computes each
  player's net local adjustment from the saved Deal log (Fixed: `+amount`;
  Transfer: `-amount` source / `+amount` destination; Profit Split: no
  balance effect) and layers it on the cached balance everywhere a balance
  is shown or capped against (Deals home list, Transfer's source balance
  and target list).
- [x] On-screen success/failure feedback (`Alert.alert`) on every Deal
  save/end, replacing silent navigation.
  "Ratio: according to stake" — meaningless with no stake set — is now a
  disabled `RadioOption`; toggling stake off auto-switches away from it if
  it was selected.
- [x] History's Profit-Split row summary now shows stake details if a
  stake is set, else payout details if a payout is set, else neither
  (`src/db/dealText.ts::dealSummary`) — previously showed nothing useful
  when only one of the two was configured.
- [x] Per-Deal share, text or PDF (`src/db/export.ts`: `shareDealAsText`
  via RN's `Share.share`, `shareDealAsPdf` via `expo-print` +
  `expo-sharing`) — offered only for Stake/Profit-Split rows in History,
  since Fixed and Transfer deals have no player-facing notification need.
- [x] **Renamed "Profit split" → "Stake and Profit splits"** everywhere
  user-facing (deal-type picker, screen/stack titles, History filter
  chip, CSV labels) — the sub-concepts "Stake" and "Payout" inside the
  form keep their own names.
- [x] Transfer: picking a different recipient after an amount/reason is
  already entered now confirms first (would otherwise silently
  misattribute what was typed) rather than switching immediately.
- [x] Bottom tab bar hidden on every Deals sub-screen except the Deals
  home list (`RootTabs.tsx`, via `getFocusedRouteNameFromRoute`) — these
  are single-purpose task flows, and it was one more variable in the
  keyboard-avoidance math below.
- [x] **Keyboard covering the bottom-most field in a form — three
  attempts before landing on a correct fix.** First pass added
  `KeyboardAvoidingView` + header-height offset generally. Second pass
  fixed Fixed's Reason field but not Transfer's (its Amount/Reason/Submit
  footer is pinned below a separately-scrolling player list) or Profit
  Split's Off-set field (the form's dynamic bottom-most field). Third pass
  tried permanent extra scroll padding + a permanently-elevated
  shrink-priority on Transfer's player list — this visibly, permanently
  shrank the list even with the keyboard down (a ScrollView's un-styled
  outer container sizes to its own content, so a large static
  `paddingBottom` inflated its measured size at rest, stealing space from
  its sibling). Final, correct fix: new `useKeyboardVisible()` hook
  (`src/hooks/useKeyboardVisible.ts`) tracking actual
  `keyboardWillShow`/`keyboardWillHide` events — not field focus/blur,
  which restores too early (tabbing between fields) or not at all
  (keyboard dismissed by tapping outside, not by blurring the field).
  Transfer's list-shrink-priority and scroll padding, and Profit Split's
  scroll padding, now key off that hook: expanded only while the keyboard
  is actually on screen, restored immediately when it closes, however it
  closed. User-confirmed fixed on a real device.
- Verified: `tsc --noEmit` clean and `expo export --platform ios` bundles
  cleanly after each round; final keyboard fix confirmed working on the
  user's own device (prior two rounds were not — logged here as the
  record of what didn't work, not just what did).

### "Deals" mobile app — History cleanup, End confirm+reason, Payout lifespan (2026-09-21)
- [x] **History rows no longer repeat the deal-type name** ("Fixed —",
  "Transfer —", "Stake and Profit splits —") — the row's icon plus
  `dealSummary()` underneath already say what kind of deal it is. New
  `dealRowTitle()` (`src/db/dealText.ts`) used only for the row itself;
  Transfer keeps its "source → destination" since that's not inferable
  from the icon alone. `dealTitle()` (the full type name) is unchanged
  and still used where there's no icon to lean on — the share action
  sheet's title, and the first line of shared text/PDF.
- [x] **Ending an arrangement now requires a reason and a confirmation
  dialog** — previously a single tap, no undo, no record of why. Tapping
  "End arrangement" reveals a required Reason field in place; a second
  tap opens a real confirm dialog ("can't be undone"), only then ends
  it. The reason is saved on the `PROFIT_SPLIT_ENDED` record and now
  shows up everywhere that record is referenced: History's summary, the
  read-only detail screen, the CSV export, and shared text/PDF.
- [x] **"Until" (Stake's Renews condition) is a real calendar picker** —
  `@react-native-community/datetimepicker`, `minimumDate` set to today so
  a past date can't be selected at all. Updated mid-work to the
  library's current `onValueChange`/`onDismiss` API after `onChange` was
  flagged deprecated at runtime.
- [x] **New Payout lifespan** — Indefinite / Until debt clears / Until a
  set amount is reached, decided via a short design exchange (see that
  conversation for the fuller reasoning): "debt clears" checks the
  player's live overall balance (the same figure Fixed write-off already
  reads), and — because that data already exists — the app can actually
  *do* something with it: a banner nudges the Owner to end the
  arrangement once the balance has cleared, checked whenever the screen
  is opened. The cumulative-cap option is recorded and shown but
  **can't be enforced or nudged** — the app has no record of individual
  payout events to sum against it, the same limitation Stake's existing
  Until/Number of times/Max value already have. The whole Lifespan
  section is hidden until a real (applicable) split method is chosen,
  not while the default, possibly-inapplicable selection is still
  showing.
- [x] Deals home's "Stake and Profit splits" button shows an ACTIVE
  badge when the player already has a live arrangement, re-checked on
  every screen focus.
- Verified: `tsc --noEmit` clean, `expo export --platform ios` bundles
  cleanly after each change.

### Multi-tenancy — schema-per-tenant via django-tenants (2026-09-21)
The user is building this as a product for multiple clubs (2 confirmed,
possibly 5-20 if it goes well), not just the one club this schema
implicitly assumed. Decided against both a fork-per-client codebase and
row-level tenancy (a `club_id` on every table) — for financial/
reconciliation data specifically, a missed `.filter(club=...)` is a real
cross-client data leak, not a cosmetic bug. **Schema-per-tenant** instead:
each club's data lives in its own Postgres schema, physically separate,
enforced by the database rather than by remembering a filter everywhere.
Done now, pre-launch, specifically because it's far cheaper before any
client's real data exists than after.

- [x] **`django-tenants==3.14.0`** added. New `tenants` app: `Client`
  (`TenantMixin` — one row per club, `auto_create_schema=True` so saving
  one creates+migrates its schema automatically) and `Domain`
  (`DomainMixin` — maps a hostname to a Client; tenant resolution is via
  the request's Host header, stripped of port, exact match required).
- [x] `INSTALLED_APPS` split into `SHARED_APPS` (public schema:
  `django_tenants`, `tenants`, `contenttypes`, plus the apps with no
  models — `staticfiles`/`corsheaders`/`rest_framework`) and
  `TENANT_APPS` (everything else — `accounts`, `gaming`, `payments`,
  `admin`, `auth`, `sessions`, `token_blacklist`, both Celery apps —
  replicated into every club's own schema). `contenttypes` deliberately
  listed in both, per django-tenants' own requirement.
  `DATABASE_ROUTERS = ['django_tenants.routers.TenantSyncRouter']`;
  `TenantMainMiddleware` first in `MIDDLEWARE`; DB engine switched to
  `django_tenants.postgresql_backend` in both `local.py`/`production.py`.
- [x] Local dev DB reset clean (pre-launch, disposable demo data) and
  rebuilt: `migrate_schemas --shared` for the public schema, then a
  `test1` tenant created and seeded via `seed_demo_data` (wrapped by
  django-tenants' `tenant_command`) — verified real cross-tenant
  isolation end to end: `owner1`/`demo-pass-1` logs in successfully
  against `test1`'s domain and 401s against an empty second tenant with
  the identical credentials, over real HTTP requests through
  `TenantMainMiddleware`, not just at the ORM level.
- [x] New `onboard_club` management command (named to avoid colliding
  with django-tenants' own built-in `create_tenant` command, confirmed by
  hitting that collision directly): `manage.py onboard_club <schema_name>
  <name> <domain...> [--seed]` — creates the Client + Domain rows and
  optionally seeds demo data, the entire "provision a new client"
  operation in one command. Deliberately no admin UI for this yet — at
  2-20 clients, a developer-run command for an infrequent operation is
  the right amount of tooling; a real platform-admin panel is a later
  problem, not blocking today.
- [x] **Full existing test suite (187 tests) migrated and green.** Plain
  `TestCase`/DRF `APITestCase` can't see any TENANT_APPS table at all
  (they run against the public schema) — new `lpc_backend/testing.py`
  provides drop-in `TestCase`/`APITestCase` built on django-tenants'
  `TenantTestCase`, with two bugs in that base class worked around
  explicitly (documented in the module): (1) its default test domain
  doesn't match Django's test client's default `Host: testserver`, so
  every request 404'd at the tenant-resolution middleware regardless of
  view correctness; (2) `TenantTestCase.setUpClass` never calls
  `super().setUpClass()`, which silently skips Django's own activation of
  a class-level `@override_settings(...)` decorator — surfaced by
  `payments/tests.py`'s Paystack-signature tests, which run against real
  settings instead of the overridden test secret with no error, just a
  wrong result. All three apps' `tests.py` updated to import from
  `lpc_backend.testing` instead of `django.test`/`rest_framework.test`
  directly — nothing else about how the tests are written changed.
- [x] `Procfile`'s release step: `migrate` → `migrate_schemas`.
- [x] Incidental fix, unrelated to tenancy: the Mac's LAN IP had changed
  (`192.168.100.2` → `192.168.88.12`, a Wi-Fi reconnect) since the last
  session, breaking the mobile app's connection to the dev backend
  independently of this work — caught while verifying the LAN-IP request
  path still resolves tenants correctly; updated `ALLOWED_HOSTS`,
  `mobile/src/api/config.ts`, and the `test1` tenant's `Domain` rows to
  match. Confirmed the exact mobile-app request path (login + players
  fetch over the LAN IP) still works end to end under the new setup.
- Not yet done: a real platform-admin surface for onboarding/managing
  clients (currently the `onboard_club` command, run by a developer —
  see above); tenant-aware Celery Beat (no periodic tasks exist yet, so
  nothing depends on this today, but `django-tenants` + scheduled tasks
  needs its own solution when one is added — plain Beat has no schema
  concept); the mobile app's "resolve club → API base URL" step (today
  it hits one fixed `API_BASE_URL`, fine while there's one club to test
  against, but will need a real "which club" resolution step before a
  second real club's data needs to be reachable from the app).

### A genuine site-wide Django admin login, not tied to any club (2026-09-21)
`django.contrib.admin`/`auth`/`sessions` and `accounts` were TENANT_APPS
only — every StaffUser, including any superuser, only ever existed inside
one club's own schema, so `/admin/` was necessarily that club's admin,
logged in as that club's own staff. Requested explicitly: a real
platform-wide admin, separate from every client.

- [x] `accounts`, `admin`, `auth`, `sessions` now listed in **both**
  `SHARED_APPS` and `TENANT_APPS` (same pattern already used for
  `contenttypes`) — their migrations now also run against the `public`
  schema, giving it its own, independent `accounts_staffuser` table
  (and everything else those apps need) separate from every club's.
- [x] The `public` schema is now itself registered as a tenant (a
  `Client` row with `schema_name='public'`) with its own `Domain`
  (`admin.localhost` in dev) — `TenantMainMiddleware` can only route a
  request into a schema that has a matching Domain row, public included.
- [x] `manage.py createsuperuser`, run with no tenant specified, now
  does exactly what's expected: defaults to the `public` schema, so the
  resulting superuser exists there only. Verified real isolation:
  `admin` exists in `public`'s `accounts_staffuser` and does **not**
  exist in `test1`'s.
- [x] One rough edge, hit and worked around while wiring this up: the
  first `migrate_schemas --shared` after this change failed
  (`relation "auth_permission" does not exist`) because the *previous*
  `--shared` run (before these apps were shared) had already recorded
  their migrations as "applied" in public — django-tenants' migration
  executor marks every app's migrations as applied in its bookkeeping
  table regardless of whether the router actually let the tables get
  created, so Django's `migrate` saw "already applied" and skipped
  re-running them for real this time. Fixed by clearing the stale
  `django_migrations` rows for the newly-shared (and, to keep the
  ledger internally consistent, the still-tenant-only) apps in `public`
  before re-running — a one-time fix, not something that recurs.
- [x] `StaffUser.role` (required, no default) isn't set by
  `createsuperuser` — it has no opinion on custom fields outside
  `REQUIRED_FIELDS`. Ends up `''` rather than erroring (Django's
  `CharField` defaults to an empty string, which satisfies the column's
  `NOT NULL`). Harmless — `is_superuser` bypasses every permission
  check this app has, `role` is never consulted for this account — but
  cosmetic: `StaffUser.__str__`'s `get_role_display()` shows nothing
  for it. Not fixed; none of the existing Role choices (Cashier/
  Accountant/Owner/Floor Manager) fit a platform-wide account anyway.
- Verified: full 187-test suite still green after the SHARED_APPS
  change.

### Game/Table selection at start + two-step chip custody (2026-09-21)
New: a real "Start game-day" flow (Game → Table → Buy-in), and a
two-step model for how chips move — the house issues chips to the player
(a custody balance, not tied to any table), and separately the player
puts them into play at a table. Confirmed via a follow-up: buy-in is an
independent choice each night with a pre-filled default (not baked into
the table); the default buy-in auto-fires with **no** Floor Manager PIN
(the one deliberate automation); leaving a table became a 3-way
disposition, and the counted amount is never capped at the original
buy-in (winnings/losses). See `SCHEMA.md`'s matching dated entry for the
full modeling rationale.

- [x] **New `Game`/`Table` models** — `Game(name)`, `Table(game, name,
  default_buy_in)`. "One table per game, for now" is a seed-data/UI
  convention, not a DB constraint. `GameDay` gains nullable `game`/`table`/
  `buy_in_amount` — the last **snapshotted** from `table.default_buy_in` at
  open time (same precedent as `Transaction.conversion_rate`), editable
  before confirming. Owner-managed CRUD for games/tables/buy-ins is
  explicitly parked — the two initial games/tables (Texas Hold'em/Omaha,
  one table each, ₦500k/₦100k) are seeded via a data migration
  (`0011_seed_games_and_tables`). New read-only `GET /api/games/` and
  `GET /api/tables/?game=<id>` back the flow's first two steps.
- [x] **Chip custody**: two new `Transaction.Type`s, `TABLE_BUY_IN`/
  `TABLE_CASH_OUT` (new `table` FK, set only on these) — following the
  exact precedent `PROFIT_SPLIT_STAKE` already established: tracked, but
  deliberately outside `selectors.DEBIT_TYPES`/`CREDIT_TYPES`, so neither
  ever touches `player_balance`, `player_game_day_balance`, or
  `GameDaySummary`'s chips figures (still computed purely from
  `CHIPS_OUT`/`CHIPS_IN`, unchanged) — explicit regression tests prove
  this bit-for-bit. New selectors `player_chips_in_hand`/
  `table_chips_in_play` compute the custody/table-side figures live. A
  new **Table ledger** (`GET /game-days/<id>/table-ledger/`) is the fifth
  view over `Transaction`, for physical chip reconciliation — its
  `running_balance` uses a different sign convention from every other
  ledger (`TABLE_BUY_IN` adds, `TABLE_CASH_OUT` subtracts) since it means
  "chips in play here," not a player's owed balance.
- [x] **Seating auto-issues the default buy-in**: `seat_player`, when the
  game-day has a table+buy-in set and the player has no `CHIPS_OUT` yet,
  now auto-creates a `CHIPS_OUT` (house → player) with **no PIN**, wrapped
  atomically with the seat itself (a rejection — e.g. `chips_limit`
  exceeded — rolls the seat back too, rather than leaving someone seated
  but unchipped). `record_transaction`'s `CHIPS_OUT` branch separately
  auto-links a `TABLE_BUY_IN` for the full amount (player's own portion
  *plus* any Profit Split house portion — the total chip value actually
  put into play) whenever the player has an active seat at the game-day's
  table — this applies to *every* `CHIPS_OUT`, including a manual rebuy
  through the normal endpoint, which still requires its PIN exactly as
  before (the linked `TABLE_BUY_IN` just reuses that same witness, no
  second PIN). A private `_skip_pin_check` param (never exposed via any
  serializer/view) is the only way to bypass the PIN, used solely by
  `seat_player`'s automatic path.
- [x] **Leaving a table is now a 3-way disposition**
  (`gaming.services.LeaveDisposition`), chosen at the moment the seat is
  freed: `NO_RETURN` (unchanged — nothing counted, no PIN), `HOLD` (FM-PIN
  count moves chips off the table into the player's own custody —
  `TABLE_CASH_OUT` — without reducing what they owe the house), `CASH_OUT`
  (the same count, chained into `CHIPS_IN`, one PIN covering both linked
  rows). No new field records which happened — always derivable from which
  `Transaction` rows (if any) accompany `left_at`, matching this schema's
  "compute, don't store" convention throughout. The counted amount is
  never capped at the original buy-in, proven with an explicit
  winnings-example test (left with *more* than bought in) and a
  losses-example test (left with *less*).
- **Deliberately not built this round**: general cross-table chip
  movement (moving custody chips to a *different* table) — flagged
  directly by the user as "not fully defined yet." The `player_chips_in_hand`
  selector and the balance-neutral `TABLE_BUY_IN` type are the foundation
  for it, but no dedicated endpoint/UI exists yet, since `GameDay.table`
  is still singular (one table per game-day) — there's nowhere for such a
  move to go until multi-table support is designed. `TransactionViewSet`
  explicitly rejects a direct `TABLE_BUY_IN`/`TABLE_CASH_OUT` POST (mirrors
  the existing `PAYOUT` block) so this stays a clean, fully
  system-orchestrated pair rather than a half-built public surface.
- 24 new backend tests (`StartGameDayFlowTests`,
  `AutomaticTableBuyInTests`, `LeaveTableDispositionTests`) — 211/211
  passing, was 187. Verified live against the real dev DB (`test1`
  tenant schema) via a disposable throwaway game-day/player: automatic
  buy-in issued correctly with no PIN, custody/table-in-play figures
  correct, and the cash-out disposition correctly rejected an incorrect
  Floor Manager PIN — then fully cleaned up; real game-day history
  confirmed untouched throughout.
- Frontend (Start-game-day flow, 3-way leave UI, Table ledger view) not
  yet built — backend-first, matching this project's established
  sequencing convention.

### Revert two-step chip custody back to one step (2026-09-21)
The Start-game-day flow (previous entry) shipped its frontend half this
same day — but every normal buy-in fires the auto-pair (`CHIPS_OUT` +
`TABLE_BUY_IN`) at once, so the Cashier's ledger always showed two rows
for one buy-in. Reported back as confusing ("what's the difference, why
are they both there"), and on investigation `HOLD`/`CASH_OUT` (the only
path that ever creates a `TABLE_CASH_OUT`) turned out to be unreachable
from the frontend — "Leave Table" always POSTs an empty body, defaulting
to `NO_RETURN`, and "return chips" happens via a separate, pre-existing
`CHIPS_IN` call instead. User's call: full removal, not just disabling
the auto-pairing — `CHIPS_OUT` alone represents a buy-in again, exactly
like before this feature existed.

- [x] Removed `Transaction.Type.TABLE_BUY_IN`/`TABLE_CASH_OUT` and the
  `table` FK on `Transaction` (migration `0014`, which also deletes any
  existing rows of those two types — pure duplicates of information the
  paired `CHIPS_OUT` already carries, so nothing real is lost).
- [x] `record_transaction`'s `CHIPS_OUT` branch no longer auto-links a
  `TABLE_BUY_IN` — seating still auto-issues the default `CHIPS_OUT` with
  no PIN (that automation was separately requested and stays), just
  without a second linked row.
- [x] `leave_table` is back to its pre-feature shape —
  `leave_table(game_day, player, operator=None)`, just sets `left_at`.
  `LeaveDisposition`/`LeaveTableSerializer` removed entirely (the frontend
  never populated them, so this is a no-op from the app's point of view).
- [x] Removed `player_chips_in_hand`/`table_chips_in_play`/
  `game_day_table_ledger` selectors and the Table ledger endpoint
  (`GET /game-days/<id>/table-ledger/`) — back to four ledger views.
- [x] Removed `TransactionViewSet.create`'s now-pointless
  `TABLE_BUY_IN`/`TABLE_CASH_OUT` guard, and `chips_in_hand` off
  `GameDaySeatedPlayerSerializer`.
- **Unaffected, stays exactly as-is**: `Game`/`Table` models,
  `Game.max_players`, `GameDay.game`/`table`/`buy_in_amount`, and the
  "Start game-day" 3-step flow (`StartGameDayModal.vue`) — this revert is
  only the custody *tracking* layer, not game/table selection itself.
- Removed the 19 tests that covered only the reverted behavior
  (`AutomaticTableBuyInTests`, `LeaveTableDispositionTests`) — 136/136
  passing, was 155. `LeaveTableTests`/`StartGameDayFlowTests` needed no
  changes, confirming the simplified signatures are drop-in compatible
  with every existing caller.
- Frontend: removed the `TABLE_BUY_IN`/`TABLE_CASH_OUT` entries from
  `constants/transactionTypes.js` (added earlier the same day to label
  the now-removed rows) — no other frontend change needed, since the
  Leave Table UI never sent the disposition params this removes.

### Payout-failed badge on the Cashier's player panel (2026-09-23)
Item #8 off the "what am I missing" review — a payout that lands
`TRANSFER_FAILED` (Owner approved it, but the Paystack transfer itself
didn't go through) was only ever visible in the Owner's Payouts view; the
Cashier who initiated it had no way to know without asking. Chose to
surface it as a status badge, reusing the same "field" the player panel
already uses for "Left the table"/chips-limit — not a separate
notification system.
- [x] New `selectors.player_has_failed_payout(player, game_day)` — any
  non-voided `PAYOUT` transaction still sitting at `TRANSFER_FAILED`
  tonight. Clears itself the moment the Owner retries successfully
  (`APPROVED`) or rejects it (`REJECTED`+voided) — same `Transaction` row,
  no separate acknowledge step.
- [x] `GameDaySeatedPlayerSerializer.payout_failed` — exposed on both the
  seated-players list and single-player detail endpoints the Cashier's
  page already polls.
- [x] Frontend: a red `payout-failed-badge` next to the existing
  "Left the table"/chips-limit badge on the player panel — additive, not
  exclusive, since a departed player can also have a stuck payout.
- Two new backend tests (158/158 passing); `npm run build` clean.
- **Discarded from the same list**: #1 (cash drawer reconciliation) and
  #6 (per-dealer/service-staff tip summary) — not being pursued.
- **Deferred to Phase F backlog** (below): #2 (void-after-return-posted
  can create a silent excess), #3 (idle/session timeout), #4 (shift
  handoff), #5 (forgotten entries after close), #7 (duplicate player
  registration), #9 (printable end-of-night report).

### Masseuse/Dealer/Service staff roles + tip-category rename (2026-09-23)
Two related but independent changes, both from "add dealer and masseuse to
the list of staff an owner can add":
- [x] ~~Three new `StaffUser.Role` login roles — `MASSEUSE`/`DEALER`/
  `SERVICE` — addable from the Admin page's "Staff accounts" dropdown~~ —
  **superseded the same day**, see "Masseuse/Dealer/Service corrected:
  never log in, no dashboard" below: this was wrong, all three never
  actually log in. Left here as a historical record of what was briefly
  built (including the `StaffHomeView.vue`/`homeRouteFor` redirect-loop
  fix this required) before the correction; none of it exists any more.
- [x] `Transaction.TipCategory`'s two values renamed — `DEALER` (anonymous/
  aggregate) is now `SERVICE_STAFF` ("Service staff"), and `SERVICE`
  (named recipient) is now `MASSEUSE` — behavior of each side unchanged,
  only the label, per the Owner's explicit framing: Masseuses get tracked
  by name, "Service staff" stays the aggregate/anonymous bucket dealers
  used to be. Deliberately decoupled from the new login roles above —
  `StaffUser.Role.SERVICE` is who can log in, `TipCategory.SERVICE_STAFF`
  is who a tip gets attributed to; a real Masseuse or Dealer doesn't need
  a login for tips to work.
- [x] `accounts.ServiceStaff` (the named-recipient roster) renamed to
  `Masseuse` — matches what it's actually for now that "Service" no
  longer means the named side. `RenameModel` + a companion `RenameField`
  on `Transaction.service_staff` -> `masseuse`, plus a `RunPython` data
  migration remapping every existing row's stored `tip_category` value.
  One real migration-ordering gotcha hit and fixed: the cross-app
  `RenameModel` needed an explicit dependency on gaming's last migration,
  or the graph's topological sort was free to apply it before gaming's
  *historical* migrations that still reference the old model name,
  producing a lazy-reference error rebuilding project state from scratch.
  (`Masseuse` was generalized further to `StaffMember` the same day — see
  the correction entry below; this rename step itself still stands.)
- [x] Frontend: Floor Manager's "Service Staff" screen/tab/route renamed
  to "Masseuses" (`/masseuses`, `MasseuseListView.vue`); the Tip entry
  form's Dealer/Service radio is now Service staff/Masseuse.
- 216/216 backend tests passing (2 new role tests, `TipCategoryTests`
  renamed/updated in place); `npm run build` clean.

### Rake/tips netted out of the on-the-spot chips-returned ceiling (2026-09-23)
The 2026-09-22 "chips returned can never exceed chips issued" per-transaction
gate (`record_transaction`'s CHIPS_IN branch) compared raw `chips_out_total`
vs `chips_in_total` only — the exact bug already caught and fixed once
before, at close time, for `chips_variance` (rake/tips are chips that
legitimately never come back as a CHIPS_IN, skimmed from play / handed to
staff). Left uncorrected here, the on-the-spot check was strictly *looser*
than the close-time one: it would silently let a return through that
`game_day_chip_discrepancy` would immediately flag as an excess at close.
- [x] `selectors.game_day_chips_totals` now also returns `rake_total`/
  `tips_total`; `record_transaction`'s ceiling is
  `chips_out_total - rake_total - tips_total`, matching `chips_variance`'s
  formula exactly.
- [x] Frontend: the persistent chips-caption on the Cashier's page (added
  2026-09-22 specifically to preview this same check) now nets out
  rake/tips too, showing an extra "(₦X returnable after rake/tips)" once
  either is nonzero — otherwise unchanged, so a normal night before any
  rake/tip is recorded stays exactly as slim as before.
- 4 new backend tests (rake alone, tips alone, both stacking, and the
  error message reporting the adjusted ceiling) — 220/220 passing;
  `npm run build` clean.

**Follow-up bug, same day**: the caption still never actually showed the
rake/tips adjustment live — it was computed by filtering the frontend's
`ledger` ref, but `ledger` (and `activity`) *exclude RAKE/TIP entirely*
(`EXCLUDED_FROM_GAME_DAY_LEDGER` — they're day-level entries, not scoped to
any player), so no amount of client-side filtering could ever surface them.
- [x] New `GET /game-days/<id>/chips-totals/` endpoint (new
  `GameDayChipsTotalsSerializer`), wrapping `selectors.game_day_chips_totals`
  directly — the dedicated live data source the caption actually needed.
- [x] Frontend: `ActiveGameDayView.vue`'s chips-caption computeds now read
  from this endpoint (fetched alongside players/ledger in `refreshAll()`)
  instead of deriving anything from `ledger`.
- 1 new backend test (`chips-totals` includes rake/tips) — 221/221 passing.

### Masseuse/Dealer/Service corrected: never log in, no dashboard (2026-09-23)
Same-day correction to the earlier "Masseuse/Dealer/Service staff roles"
entry above: it added them as real `StaffUser.Role` logins (username +
password), which was wrong — clarified they never actually log in and have
no dashboard of their own.
- [x] Removed `MASSEUSE`/`DEALER`/`SERVICE` from `StaffUser.Role` entirely
  — back to Cashier/Accountant/Owner/Floor Manager only.
- [x] `accounts.Masseuse` generalized to `accounts.StaffMember` — same
  named, non-login roster the Masseuse tip category already used, now
  with a `role` field (`MASSEUSE`/`DEALER`/`SERVICE`). `Transaction.masseuse`
  still only ever points at a `role=MASSEUSE` row — enforced at both the
  serializer (queryset filter) and service layer (explicit role check,
  new `test_masseuse_tip_rejects_a_dealer_or_service_staffmember`).
- [x] `/api/masseuses/` renamed `/api/staff-members/`, with a `?role=`
  filter (mirrors `StaffUserViewSet.owners`' own role-filtering pattern) —
  used by the Tip picker and the Floor Manager's "Masseuses" screen (both
  hardcode `?role=MASSEUSE`; that screen's own scope is unchanged, still
  just the named tip-recipient roster).
- [x] New "Other Staff" section on the Admin page (Owner-only) — the actual
  place Masseuse/Dealer/Service get added from now: name + role, no
  username/password, no login.
- [x] Frontend: removed the dead `/staff-home` placeholder route,
  `StaffHomeView.vue`, and the `homeRouteFor`/`AppShell.vue` branches that
  existed only to keep those three roles from hitting an infinite redirect
  loop — none of it was ever reachable once the roles themselves were
  reverted.
- One more cross-app migration-ordering dependency needed (same shape as
  the original Masseuse rename's own gotcha — see that entry): the
  `RenameModel` had to depend on gaming's last migration, which still
  referenced `accounts.masseuse`.
- 221/221 backend tests passing; `npm run build` clean.

### Removed the original (pre-2026-09-22) cashier ledger (2026-09-23)
The everyone-at-once, unscoped ledger table — superseded by the
per-selected-player ledger feed — had been kept commented out in
`ActiveGameDayView.vue`'s template since the swap, in case that experiment
needed reverting. Confirmed no longer needed and deleted outright, along
with the stale comments pointing at it (`playerLedgerRows`' own comment,
the template's own "original cashier ledger" note). `ledgerRows`/`ledger`
themselves are unaffected — `playerLedgerRows` (the live feed) still
depends on both.

### Close Game-Day sign-off modal fix + ActiveGameDayView.vue cleanup (2026-09-23)
- [x] Fixed the sign-off (PIN) modal rendering behind the close-game-day
  summary: `CloseGameDayModal.vue`'s `.overlay` was `z-index: 100`, tied
  with `AuthorizerConfirmModal`'s own 100 — with equal z-index, later-mounted
  wins, and `App.vue` mounts `AuthorizerConfirmModal` first. Dropped to
  `z-index: 90`, matching the existing convention (`TransactionEntryModal`'s
  own overlay is already 90 for the same reason). Every other modal that
  can stay open while `AuthorizerConfirmModal` layers on top of it was
  checked — none had the same bug.
- [x] `ActiveGameDayView.vue` cleaned up at the user's request: stripped
  the file's accumulated dated/changelog-style comments ("Added
  2026-09-22 — see the Cashier layout wireframe review", "was X, now Y",
  ...) down to only what a reader would otherwise get wrong (sign/polarity
  conventions, why a fetch can't be derived from another one, cross-file
  couplings) — roughly 1180 lines to 894. Also removed two dead CSS rules
  found in the process (`.hero-caption`, `.empty-players` — no matching
  markup anywhere in the template). No behavior change; `npm run build`
  clean throughout.

### Owner/Floor-Manager-configurable Club Settings (2026-09-23)
New "Settings" screen (`/settings`, visible to both Owner and Floor
Manager) covering what used to be fixed in code:
- [x] `ClubSettings` — new singleton model (`pk=1` convention, `load()`
  classmethod), Owner-only: 5 `require_approval_*` toggles (open/close a
  game-day, return chips, add a tip, add rake) and
  `payout_auto_approve_threshold` (default ₦500,000). `GET
  /club-settings/` open to any role (the frontend needs the toggles to
  decide PIN-vs-plain-confirm); `PATCH` Owner-only.
- [x] `Table` gets 5 new Owner/Floor-Manager-editable fields:
  `max_chips_issuable`, `rake_percentage`, `small_blind`, `big_blind`,
  `max_players` (all nullable — null = no override/no cap). `TableViewSet`
  changed from read-only to a full `ModelViewSet` (read: anyone; write:
  Owner-or-Floor-Manager, same split as `StaffMemberViewSet`); `name`/
  `game`/`is_active` stay locked. `selectors.max_active_players` gained a
  table-first tier ahead of `Game.max_players`. `max_chips_issuable` is
  enforced in `record_transaction`'s CHIPS_OUT branch.
  **Corrected same day**: first built as a running/cumulative cap on total
  chips outstanding at the table (netting rake/tips like the CHIPS_IN
  ceiling) — live-tested and found wrong. The real rule: a ceiling on any
  ONE issuance only (`amount > table.max_chips_issuable`) — a player can
  buy in at the cap as many times as they like over the night, and there's
  no limit at all on total chips outstanding at once.
- [x] Each `require_approval_*` toggle is consulted inline in
  `open_game_day`/`close_game_day`/`record_transaction` — off skips the
  PIN-resolution call entirely (`owner`/`fm` stay `None`, exactly like
  every already-nullable case those fields supported before). A chip-
  discrepancy close always still requires Owner-or-FM sign-off regardless
  of the close toggle — a genuine anomaly, not the routine case it
  streamlines. CHIPS_OUT/PAYMENT_CASH have no toggle at all, unaffected.
- [x] Payout auto-approval: `approve_payout`'s funds-check + real transfer
  extracted into `_execute_payout_transfer(transaction_obj, approved_by)`;
  `initiate_payout` now calls it immediately (`approved_by=None`, the
  "auto-approved" marker) when the amount is at or under the threshold,
  instead of always landing `PENDING_APPROVAL`. No frontend change needed
  — `PayoutsView.vue`/`RejectPayoutModal.vue` only react to `status`.
- [x] Frontend: new `usePlainConfirm.js`/`PlainConfirmModal.vue` (mirrors
  `useAuthorizerConfirm.js`/`AuthorizerConfirmModal.vue`'s module-singleton
  shape, mounted once in `App.vue`) — the "still confirm, just no PIN"
  fallback when a toggle is off, wired into `StartGameDayModal.vue`,
  `useCloseGameDay.js`, and `TransactionEntryModal.vue`. New
  `stores/clubSettings.js` (mirrors `stores/gameDay.js`), fetched once
  from `AppShell.vue`'s `onMounted` alongside `gameDay.fetchCurrent()`.
  New `views/shared/ClubSettingsView.vue`, routed at `/settings` for both
  roles (Owner-only sections hidden inline via `v-if`), copying
  `AdminView.vue`'s per-section CRUD-lite pattern.
- Tests: `ClubSettingsModelTests`, `RequireApprovalTogglesTests`,
  `MaxChipsIssuablePerTableTests`, `TableMaxPlayersOverrideTests`,
  `PayoutAutoApprovalThresholdTests`, `ClubSettingsAndTablePermissionsAPITests`
  (24 new, all green) — plus 3 pre-existing payout tests updated
  (`_disable_payout_auto_approval()` helper) since their fixture amounts
  fell under the new default threshold, which is unrelated to what they
  were actually testing (manual-approval behavior).

### Whole Naira only — no kobo anywhere (2026-09-23)
Every Naira AMOUNT field, backend and frontend, is now `decimal_places=0` —
this club never deals in fractional Naira. Scoped deliberately: RATES and
PERCENTAGES are not amounts and keep their own precision — `Table.
rake_percentage`, `ConversionRate.rate_to_naira`/`Transaction.
conversion_rate` (both decimal_places=4), and `ProfitSplitArrangement`'s
`house_stake_pct`/`custom_ratio_pct` are all untouched.
- [x] Every money `DecimalField` changed `decimal_places=2` -> `0`:
  `Transaction.amount`, `GameDaySummary`'s six total/balance fields,
  `GameDay.buy_in_amount`, `Table.default_buy_in`/`small_blind`/
  `big_blind`/`max_chips_issuable`, `ClubSettings.
  payout_auto_approve_threshold`, `Player.chips_limit`,
  `ProfitSplitArrangement.cap_amount`/`max_cumulative_value`/
  `fixed_amount`/`fixed_offset` — plus every matching explicit
  `serializers.DecimalField` declaration (`gaming/serializers.py`, ~18
  fields). Two migrations (`accounts.0007`, `gaming.0020`), both plain
  `AlterField` — checked the dev DB first for any real fractional Naira
  value anywhere (none existed) before applying, so no data was rounded.
  `_apply_profit_split_stake`'s `.quantize(Decimal('0.01'))` -> `
  Decimal('1')`.
- [x] `utils/amountInput.js` — `parseAmountInput` now strips a typed `.`
  outright instead of allowing one decimal point; `formatAmountForDisplay`
  no longer has a decimal-part branch. Both call sites
  (`TransactionEntryModal.vue`'s amount field, `RosterDetailView.vue`'s
  chips-limit/deal-amount fields) needed no changes beyond this — same
  function signatures. `inputmode="decimal"` on all three -> `"numeric"`
  (the FX-rate and conversion-rate inputs elsewhere keep `"decimal"`, not
  Naira amounts).
- Note: DRF's `DecimalField(decimal_places=0)` rejects "500000.00" outright
  (extra zero decimal places, not just a nonzero fraction) rather than
  silently rounding — confirmed live. Not a practical issue since every
  money `<input>` in the app is `type="number"`/digit-stripped text, which
  never produces a trailing-zero decimal string, but worth knowing if a
  future integration ever posts a formatted amount here.

### `Table.max_chips_issuable` semantics correction (2026-09-23)
Live-tested immediately after the Club Settings entry above and found
wrong: it was built as a running/cumulative cap on total chips outstanding
at a table (net of returns/rake/tips), which blocked a normal new buy-in
once the table's cumulative issuance crossed the configured number. The
actual rule, per the Owner: it's a ceiling on any ONE issuance — a player
can buy in at the cap as many times as they like over the course of the
night, and there is no limit at all on total chips outstanding on a table
at once. Fixed in `record_transaction`'s CHIPS_OUT branch
(`amount > table.max_chips_issuable`, no totals lookup); `Table`'s own
docstring, the error message, and `ClubSettingsView.vue`'s label/help text
("Max chips per buy-in") updated to match. `MaxChipsIssuablePerTableTests`
rewritten for the corrected behavior (multiple same-cap buy-ins now
explicitly asserted to NOT raise).

### Fixed: every Cashier entry (chips, cash, rake, tip, ...) 400ing (2026-09-23)
Missed spot from the whole-Naira change above: `TransactionEntryModal.vue`'s
`doSave` built its payload with `nairaAmount.value.toFixed(2)` — always a
`".00"`-suffixed string. `Transaction.amount` is `decimal_places=0` now, and
DRF's `DecimalField` rejects a value with EXTRA (even all-zero) decimal
places outright rather than rounding it away — so every entry through this
modal (Chips Out/In, Cash, POS, Transfer, Rake, Tip — the Cashier's main
working screen) 400'd unconditionally. Fixed: `Math.round(nairaAmount.value
).toFixed(0)` — also correctly handles the one place a real fraction could
appear here (a foreign-currency amount × conversion_rate, e.g. 100 × 1547.83
NGN/unit). Confirmed live: reproduced the exact 400 with the old
`"15000.00"` payload, confirmed `"15000"` succeeds. `utils/amountInput.js`
itself and its other two callers (`RosterDetailView.vue`) were already
correct — this was the one remaining `.toFixed(2)` in the whole frontend.

### Added "Issue chips" to the require-approval toggle list (2026-09-23)
`ClubSettings.require_approval_issue_chips` (new `BooleanField`, default
`True`, migration `gaming.0021`) — CHIPS_OUT joins CHIPS_IN/TIP/RAKE in
`_APPROVAL_SETTING_BY_TYPE`; PAYMENT_CASH remains the one physical-count
type with no toggle at all. Doesn't touch `seat_player`'s own automatic
default buy-in (`_skip_pin_check=True`) — that bypass short-circuits
before this lookup is ever consulted, same as before this toggle existed.
Frontend: added to `TransactionEntryModal.vue`'s own
`APPROVAL_SETTING_BY_TYPE` and `ClubSettingsView.vue`'s `APPROVAL_TOGGLES`
list (between Close a game-day and Return chips). Tests: renamed the old
"CHIPS_OUT/PAYMENT_CASH always require a PIN" test to cover PAYMENT_CASH
only, added `test_issue_chips_needs_no_pin_once_disabled`/
`test_issue_chips_still_requires_a_pin_by_default`.

### Nav/layout fixes + Outstanding folded into Dashboard + auto-approved payout badge (2026-09-23)
Four small frontend fixes from a lo-fi nav review:
- **Top nav no longer scrolls away.** `AppShell.vue`'s `.stage` was
  `min-height: 100vh` — a box that can only grow taller than the viewport
  never actually triggers `.content`'s own `overflow-y: auto`, so the whole
  document scrolled (topbar and tabbar included) instead of just the
  content between them. Changed to `height: 100vh` (paired with the
  `overflow: hidden` already there) so `.content` is the one scrolling
  region and the topbar/tabbar stay put.
- **Game-day status pill scoped to the Cashier's screen.** It was showing
  in every role's topbar regardless of what they were looking at
  (Dashboard, Payouts, Admin, ...). Gated behind a new
  `showGameDayStatus = route.name === 'game-day'` — still shows for Owner
  too, since Owner can also reach that same route (router/index.js's
  existing comment on why it stays unrestricted for Owner).
- **`OutstandingView.vue` deleted; its content (full-activity feed + by-
  player summary, void trigger included) merged wholesale into
  `DashboardView.vue`**, which Accountant and Owner already share. Removed
  the `/outstanding` route, its `outstanding` nav tab, and the "View
  outstanding ledger" quick-link (now redundant — it's inline on the same
  page). `DashboardView.vue` now fetches `/players/` + `/outstanding/`
  alongside `/dashboard/`.
- **Payout history distinguishes Approved from Auto-approved.** A payout at
  or under `ClubSettings.payout_auto_approve_threshold` gets
  `approved_by=None` (see `_execute_payout_transfer`, 2026-09-23 session
  above) — `PayoutsView.vue`'s history badge now checks
  `status === 'APPROVED' && !approved_by` and renders "Auto-approved" in
  its own cool-blue badge (`--status-auto-approved-bg/text`, new tokens in
  `tokens.css`), instead of both cases reading as a plain "APPROVED". No
  backend change needed — `approved_by` was already on `TransactionSerializer`.

### Game Days page: user follow-up pass on the hi-fi build (2026-09-23)
Built on top of the user's own edits to `GameDaysListView.vue` (they'd
already dropped the page-header subtitle, the Status/View-link columns, the
5-card club-wide stat-grid, and the "View full profile" link — cleaned up
the dead code those left behind: an undefined `closeDetail()` call the
first edit left in place, the now-unused `displayStats`/`stats`/
`chipsVariance` computeds and their close-preview fetch, and the CSS for
everything removed). Then the actual asks:
- **Club-wide "Full ledger" panel removed outright** — this page now only
  ever shows a per-player ledger (the "tap a player" pill drill-down);
  there's no way to see every player's activity interleaved here anymore.
  `ledger`/`ledgerRows`/`playerTo` and the `/ledger/` fetch went with it.
- **List columns**: `#, Date, Rake, Balance, Payments, Chips out, Chips,
  Players` — reordered, with Payments and Chips out newly added (from the
  same frozen `GameDaySummary` the row already had).
- **Pagination dropped to 5/page** (was 7).
- **The topmost (most recent) game-day's detail now opens automatically on
  page load** — `openGameDay()` factored out of the click handler so the
  initial auto-open can reuse it without also triggering the scroll-into-
  view a real click gets.

### Hi-fi Game Days page: paginated list + inline detail + per-player drill-down (2026-09-23)
Implements the lo-fi Game Days wireframe from this session for real.
`GameDayDetailView.vue` and its standalone `/game-days/:id` route are gone —
`GameDaysListView.vue` now carries the whole thing:
- **List paginated 7/page** (client-side — the full list was already fetched
  in one call, no new endpoint), with Prev/Next + numbered page buttons and
  a "Showing X–Y of N" label.
- **Clicking "View" on a row opens that game-day's detail inline, below the
  list on the same page** (scrolls to it), instead of navigating away — the
  same stat grid, full club-wide ledger, and players-seated list
  `GameDayDetailView.vue` had, just relocated. Clicking "View" again (now
  "Hide") on the open row collapses it; a "× Close" button in the detail
  header does the same.
- **New: tapping a seated player's pill narrows the view to just their own
  activity** — a 4-box mini stat row (chips out, payments, chips returned,
  balance) plus that player's own ledger, replacing the club-wide ledger
  panel while a player's selected. No new backend endpoint: reuses
  `GET /game-days/{id}/players/{player_id}/ledger/` (already existed for
  `RosterDetailView.vue`'s own per-game-day section) — the mini stats are
  summed client-side from those rows (chips out/returned by type, payments
  by the same 4 `PAYMENT_TYPES` `gaming/selectors.py`'s
  `game_day_summary_data` already uses), voided rows excluded from the
  sums but still shown (struck through) in the ledger table itself.
- Void still works from either ledger (club-wide or per-player) — reloads
  whichever is showing afterward.
- Confirmed via search that nothing else in the app linked to
  `/game-days/:id` before removing the route.

### Fixed: "Owed to players" stat card had a hardcoded "7 players" (2026-09-23)
`DashboardView.vue`'s "Owed by players" card correctly used `totals.debtor_count`;
its sibling "Owed to players" card had a literal `7 players` in the template
instead — never wired to real data. `selectors.dashboard_totals()` now
returns a 4-tuple (`total_debt, total_credit, debtor_count, creditor_count`)
instead of 3 — `creditor_count` computed the same way `debtor_count` already
was (count of players with `balance > 0` from the same grouped query, no
extra query). `DashboardView` (gaming/views.py) adds `creditor_count` to the
response for both Accountant and Owner. Test added:
`test_dashboard_creditor_count_is_computed_not_hardcoded`.

### Hi-fi sidebar nav + FX Rates moved to Settings + rake-this-month stat (2026-09-23)
- **Hi-fi sidebar nav for Owner/Accountant/Floor Manager.** `AppShell.vue`'s
  bottom `.tabbar` is retired for these roles (Cashier still has no nav —
  `tabs.length === 0` for that role either way, unaffected) in favor of a
  left sidebar below the topbar, per the lo-fi nav review sketch: `.shell`
  now stacks `.topbar` over a new `.below-topbar` row (`.sidebar` +
  `.content` side by side, `min-height: 0` load-bearing so `.content`'s own
  scroll still works — same fix as the earlier `height: 100vh` stage change).
  `tabs` is split into `mainTabs`/`settingsTab` computeds so Settings can
  render pinned to the bottom of the sidebar, below a spacer, matching the
  sketch — `tabs` itself is unchanged, still the one source of truth.
- **FX Rates moved from Admin to Settings**, into the Owner-only block
  (`ClubSettingsView.vue`, alongside Approvals and Payout auto-approval) —
  same `/conversion-rates/`+`set_rate` endpoints, state, and markup, just
  relocated; `AdminView.vue` loses the section, its now-unused state/
  functions, and its FX-only CSS. Still gated to Owner only (the section
  itself — the Settings route stays open to Floor Manager for Tables above
  it), matching the old Owner-only Admin route's behavior exactly.
- **Owner Dashboard: "Unreturned chips" → "Total rake this month".** New
  `selectors.total_rake_this_month()` (RAKE transactions since the start of
  the current Africa/Lagos calendar month, live — not gated behind a
  game-day close the way `outstanding_chips_total()`'s `GameDaySummary` rows
  are). `DashboardView` (gaming/views.py) now sends `total_rake_this_month`
  instead of `outstanding_chips` for OWNER; ACCOUNTANT's response is
  unchanged (`outstanding_chips`, unaffected — this was an Owner-dashboard-
  only ask). Frontend: `DashboardView.vue`'s 3rd stat card branches on
  whichever field actually came back.

### Owner Dashboard's per-load computation, explained (not fixed) (2026-09-23)
Asked, not filed as a bug: `GET /dashboard/` (gaming/views.py's
`DashboardView`) recomputes everything from raw `Transaction` rows on every
single request, no caching, no stored running totals anywhere:
- `selectors.dashboard_totals()` — every non-voided Transaction with a
  player, grouped by player and summed (`signed_amount`) in one query, then
  split into "owed by"/"owed to"/debtor-count with a **Python loop over
  every player** (not done in the DB) — the heaviest of the three, and the
  one that gets slower as the player roster grows, independent of how much
  activity happened recently.
- `selectors.main_account_balance()` (Owner only) — every MAIN_ACCOUNT_FILTER
  Transaction ever posted, summed.
- `selectors.outstanding_chips_total()` (Accountant) / `total_rake_this_month()`
  (Owner, new this session) — the former sums every closed game-day's
  `chips_variance` ever recorded; the latter scopes to the current month, so
  it's the one number here that doesn't grow unbounded with the club's age.
At this club's current scale (per PLAN.md's own "accepted trade-off" note on
the Payouts page's client-side filtering) this is fine — flagged here only
because the question was asked, not because it's misbehaving. If it ever
needs to change, the shape would likely be a stored per-player running
balance (maintained incrementally by `record_transaction`, the way
`GameDayPlayer`/`GameDaySummary` already snapshot other totals) rather than
recomputing the whole ledger on every dashboard load.

### "Deals" — web version, backend-wired (2026-09-23)
The Expo mobile app (2026-09-20/21 entries) is deliberately local-only —
every Deal write goes to on-device SQLite, exported as CSV for manual
reconciliation later, an explicit stopgap "before the rest of the Owner app
exists on mobile." It does now, so this is the real version: a new
Owner-only "Deals" section in the web app, calling the same backend
endpoints the mobile app's local-only build never did
(`/api/deals/transfer/`, `/api/deals/profit-split/`, `/api/transactions/`
for Fixed) — every action here creates real `Transaction`/
`ProfitSplitArrangement` rows immediately, no CSV step. New player list ->
deal-type picker -> form flow, same shape as the mobile app's own
navigation stack (`DealsHomeScreen` -> `DealTypePickerScreen` -> Fixed/
Transfer/ProfitSplit).

- [x] **New backend endpoint**: `GET /deals/profit-split/active/`
  (`ActiveProfitSplitArrangementsView`, Owner-only) — every currently-active
  arrangement club-wide, one query, feeding the player list's "Stake/Profit
  split active" badge without an N+1 per-player status call (the mobile
  app's own `getActiveProfitSplitPlayerIds` computed this from its local
  log instead, since it had one; the web version doesn't). 2 new tests
  (252/252... see full-suite count below).
- [x] **`DealsListView.vue`** (`/deals`) — player list, search, live
  balance, the active-arrangement badge; a History link.
- [x] **`DealTypePickerView.vue`** (`/deals/:playerId`) — Fixed/Transfer/
  Stake-and-Profit-Split, same eligibility rules as mobile (Fixed needs
  debt, Transfer needs a positive balance, Stake/Profit Split always
  available with an ACTIVE badge) — a UX nicety only, since
  `record_transaction`/`record_deal_transfer` enforce the same caps
  server-side regardless of what this page allows clicking.
- [x] **`DealFixedView.vue`** (`/deals/:playerId/fixed`) — write-off form,
  `POST /transactions/ {type: WRITE_OFF}`. Attaches to whichever game-day
  is open right now (else Outstanding) — a narrower default than
  `RosterDetailView.vue`'s existing Deal/Write-off mini-form (which also
  offers backdating onto the just-closed game-day); that fuller control
  still lives there for anyone who needs it. This is an *additional*,
  more guided entry point, not a replacement.
- [x] **`DealTransferView.vue`** (`/deals/:playerId/transfer`) — target
  picker + amount/reason, `POST /deals/transfer/`. Always Outstanding
  (`game_day=null`), matching the backend endpoint itself, which takes no
  game-day at all. Same "changing recipient mid-entry confirms first"
  guard as mobile.
- [x] **`DealProfitSplitView.vue`** (`/deals/:playerId/profit-split`) —
  current-arrangement status card (live `covered_this_period`/
  `cumulative_covered`/`available_stake_this_period`/exhausted state) +
  End action (confirm-only — see below), plus the create form (Stake/
  Payout as separate opt-in toggle sections, matching the mobile mockup).
  **Two real departures from the mobile version, both because this talks
  to the actual model instead of a local log:**
  - Stake/Payout "off" isn't an omitted field — the model has no such
    state. "Stake off" sends `house_stake_pct`/`cap_amount` as `0`;
    "Payout off" sends `payout_split_method: CUSTOM_RATIO,
    custom_ratio_pct: 0` (a real, harmless no-op) rather than the default
    `STAKE_RATIO`, which the backend rejects outright when
    `house_stake_pct` is 0 (`_validate_profit_split_arrangement`).
    "Ratio: according to stake" auto-switches away (to Custom Ratio) the
    moment Stake is toggled off, same rule as mobile.
  - Ending an arrangement has **no reason field** — mobile's local-only
    "End confirm+reason" doesn't correspond to any real column;
    `deactivate_profit_split_arrangement` only ever sets
    `is_active`/`deactivated_at`. Confirm-only here.
- [x] **`DealsHistoryView.vue`** (`/deals/history`) — every
  `WRITE_OFF`/`DEAL_TRANSFER_OUT`/`DEAL_TRANSFER_IN`/`PROFIT_SPLIT_STAKE`
  transaction ever recorded, filter chips, void wired the same as every
  other ledger view (voiding a Transfer leg voids its linked leg too,
  already true server-side since 2026-09-20). Money-movement feed only —
  doesn't separately list an arrangement's own create/end events (no
  money moves on either); see the player's own Profit Split screen for
  that.
- [x] `constants/transactionTypes.js` gained real labels for
  `DEAL_TRANSFER_OUT`/`DEAL_TRANSFER_IN`/`PROFIT_SPLIT_STAKE` — previously
  unregistered there entirely (rendered as raw enum text wherever
  `LedgerTable.vue` showed one, which nothing had until this History page).
- [x] New "Deals" sidebar tab, Owner-only, between Main Account and Admin.
- Verified live against the dev DB: created two throwaway players, gave
  one debt (CHIPS_OUT + close-with-discrepancy) and one a positive balance
  (PAYMENT_TRANSFER credit), then hit every new endpoint with the exact
  payload shapes the Vue forms construct — Fixed write-off, Transfer, and
  both Profit Split "off" mappings (Stake-off-Payout-on and
  Stake-on-Payout-off) — all confirmed correct via curl before cleaning up
  every created row (arrangements, transactions, game-day, players).
  `npm run build` clean; `makemigrations --check` clean (view/URL-only
  backend change, no model change).

### Phase D — Platform Administrator role + Integration Settings
Today the Paystack integration (secret/public keys) is env-var-only (`settings.PAYSTACK_SECRET_KEY`/`PAYSTACK_PUBLIC_KEY`, read directly by `payments/paystack_client.py`) — there is no interface to configure it, by anyone. This phase gives it a real interface, owned by a **new role**, not folded into Owner:
- [ ] Add `PLATFORM_ADMIN` to `StaffUser.Role` (currently `OWNER`/`CASHIER`/`ACCOUNTANT`) — new migration, new permission class(es) alongside the existing `IsOwner`/`IsCashierOrOwner`/`IsOwnerOrAccountant`
- [ ] New DB-backed integration-settings model (singleton, like `PaystackAccount`'s `MAIN` row) to hold what's currently env-var-only: secret key, public key, webhook secret, preferred DVA bank, etc. — secret-bearing fields write-only/masked in API responses, mirroring `FloorManager.pin_hash`'s existing write-only pattern (never echo a live secret back)
- [ ] `payments/paystack_client.py` reads from this DB config (existing env vars stay as a documented local-dev fallback, not removed outright) — needs a caching/invalidation strategy since this is read on every Paystack call
- [ ] New endpoint(s): read/update the integration settings, restricted to `PLATFORM_ADMIN` + `OWNER`
- [ ] New screen in the **same Vue app** (decided over a Django-admin-panel alternative) — role-gated to Platform Admin + Owner, consistent auth/UX with the rest of the app
- [ ] Re-confirm scope before backend work starts: "gaming account details" beyond the integration keys likely means the preferred bank for DVA provisioning (`create_dedicated_account`'s `preferred_bank` param, currently hardcoded `'wema-bank'`) rather than any per-player data — per-player Gaming Accounts are already auto-provisioned via Paystack's API and have no separately-configurable "account number" today

### Phase E — Production readiness
- [ ] Paystack Dedicated NUBAN business KYC approval (external dependency, pending — blocks live Gaming Account DVAs)
- [ ] Real Paystack live keys + production webhook URL (currently test keys + local ngrok tunnel only) — likely superseded by Phase D's DB-backed config once that exists
- [ ] Deployment target decision (Railway, matching the user's Leyyow Affiliates project, is the likely default — needs confirming, not assuming)
- [ ] Production environment/secrets management

### Phase F — Backlog (deliberately deferred, revisit only if requested)
- [ ] Worker/Dealer first-class user-types (tips currently free-text `source`, not a recipient reference)
- [ ] WhatsApp interface + full notification matrix (explicitly "still open" in CONCEPT.md, out of v1 scope from the start)
- [ ] Fraud/transfer-limit settings UI (per-transaction, per-24hr, per-recipient-frequency)
- [ ] Period-over-period reporting (weekly/monthly trends, top debtors)
- [ ] Search/filter/export across player lists, game-day history, ledgers
- [ ] "Unattributed payment" queue (money landing outside the DVA-linked flow)
- [ ] Flag a void at void-time when it would silently create/change a chips
  excess (voiding a `CHIPS_OUT` after its matching `CHIPS_IN` already
  posted) — currently only surfaces later, at close, via `chips_variance`
- [ ] Idle/session timeout at the Cashier desk (a logged-in session left
  unattended has no auto-lock today)
- [ ] Shift handoff — no record of "Cashier A hands off to Cashier B"
  mid-game-day
- [ ] A path back in for a forgotten entry discovered after close (deal/
  write-off can still post to a closed game-day; nothing else can)
- [ ] Merge/delete path for a duplicate/mistaken player registration
  ("+ New Player" always creates a real, permanent `Player` row)
- [ ] Printable/exportable end-of-night report for the Cashier to hand over

---

### Owner Dashboard game-day widget made opt-in; Players table gets a ⋮ actions menu; Deals folds into it (2026-09-24)
Two requests handled together since the second effectively replaces part of
the first-built "Deals" feature (2026-09-23 entry above):

**Dashboard's open/operate-game-day card is now Owner-configurable, off by
default.** New `ClubSettings.owner_dashboard_game_day_enabled` (Boolean,
default `False`) — a visibility toggle, not a sign-off one, so it's a new
field alongside (not folded into) the `require_approval_*` toggles; the
Settings screen gets its own small "Dashboard" section for it, with the
same switch component as "Require approval". `DashboardView.vue`'s
`game-day-card` block now checks `auth.isOwner &&
clubSettings.current?.owner_dashboard_game_day_enabled` instead of just
`auth.isOwner`.

**Players table trimmed to Code/DVA, Name, Balance, Chips limit** ("Chips
used today" and the old "View →" link column are gone; the row itself still
navigates to the full profile on click) **plus a header-less ⋮ actions
column** — new generic `RowActionsMenu.vue` (click-outside-to-close popover,
`items`/`select` props, no API calls of its own — same "purely
presentational" split as `LedgerTable.vue`). Actions, Owner-only except
View ledger:
- **Deal** → `router.push('/deals/:id')` straight to the existing
  DealTypePickerView — no intermediate player-picker needed since the row
  is already the player.
- **Chips limit** → new `ChipsLimitModal.vue`, same `PATCH /players/{id}/
  {chips_limit}` RosterDetailView's own inline edit already used, as a
  modal.
- **View ledger** → new `PlayerLedgerModal.vue`, a large modal with a
  game-day picker + `LedgerTable`, mirroring RosterDetailView's "Any
  game-day's activity" section — except the picker is scoped to games this
  player actually played in, not every game-day club-wide. New
  `GameDayViewSet.get_queryset` filter: `?player=<id>` →
  `GameDay.objects.filter(seated_players__player_id=player_id)`. Unlike
  Payout below, this menu item is never disabled — a player with no
  game-days yet just sees the modal say so.
- **Payout** → new `DirectPayoutModal.vue` + new backend path
  `services.initiate_direct_payout` / `POST
  /api/transactions/direct-payout/` (Owner-only, checked the same manual-role
  way `TransactionViewSet.create()` already gates `OWNER_ONLY_TRANSACTION_TYPES`).
  This is genuinely new, not a reuse of the existing Cashier payout: asked
  directly, since `initiate_payout` requires an open game-day, caps the
  amount at that game-day's own winnings, and requires the player to have
  left the table — none of which make sense from the Players page. The new
  path pays out (up to) the player's LIFETIME balance
  (`selectors.player_balance`), no game-day involved at all
  (`game_day=None` on the resulting Transaction — same convention as any
  other Outstanding entry), and the Owner picks the amount ("either all or
  some of the outstanding, but not more — this isn't a bank"), enforced
  both client-side and server-side. Still funnels through
  `_execute_payout_transfer`/the auto-approval threshold, still requires a
  default bank account first — if there isn't one, the modal opens the
  existing `PlayerBankAccountModal.vue` (same stacked-modal-then-retry
  pattern `ActiveGameDayView.vue`'s own payout button already uses), not a
  new bank-account form.

**The standalone Deals section is retired**, per direct confirmation once
the ⋮ menu's Deal action made it redundant: `DealsListView.vue` (player
picker) and `DealsHistoryView.vue` (club-wide feed) are deleted, along with
their routes and the "Deals" sidebar tab. Deal history didn't just
disappear — it moved onto `DealTypePickerView.vue` itself (now fetches and
renders this ONE player's own WRITE_OFF/DEAL_TRANSFER_OUT/
DEAL_TRANSFER_IN/PROFIT_SPLIT_STAKE transactions, voidable, same as the
retired page minus the filter chips and the other players). Its back-link
now points at `/roster` instead of the retired `/deals`.

Verified: `python manage.py test gaming accounts payments` (263/263,
up from 254 — 9 new tests: direct-payout success/cap/no-bank/auto-approval/
non-owner-403, the game-day player filter, and the dashboard toggle's
default+write), `makemigrations --check --dry-run` clean before writing
`0022_clubsettings_owner_dashboard_game_day_enabled.py` by hand, and
`npm run build` clean.

### A round of 8 follow-up requests: Credit limit rename, ledger/payout pages, indicator icons, payout badges, Main Account defaults, Account Code pool (2026-09-25)

1. **"Chips limit" → "Credit limit" (display-only).** The player-level
   `chips_limit` field (max unpaid chips before settling up, per-game-day)
   was being confused with a table's own `max_chips_issuable` (Settings
   screen, a different, per-buy-in cap). Every user-facing label renamed —
   RosterListView/RosterDetailView/ActiveGameDayView/TransactionEntryModal —
   the API field name is untouched (a bigger, unrequested change).
   `ChipsLimitModal.vue` renamed `CreditLimitModal.vue`; its "Max chips
   issuable at once" field label was actually WRONG before this pass (that
   description belongs to the table's cap, not this one) — fixed to "Max
   unpaid chips before settling up" with a clarifying hint.

2. **View ledger / Payout: pop-up → page.** `PlayerLedgerModal.vue` /
   `DirectPayoutModal.vue` deleted, replaced by routed pages
   `PlayerLedgerView.vue` (`/roster/:id/ledger`, BACK_OFFICE_ROLES) and
   `PlayerPayoutView.vue` (`/roster/:id/payout`, OWNER_ONLY_ROLES) — same
   logic, page chrome (back-link, `.page-header`) instead of an overlay.
   The Payout page's "add a bank account" step stays a stacked modal
   (`PlayerBankAccountModal.vue`) — only the two entry points themselves
   moved off pop-ups.

3. **Ledger performance — challenged, not built.** Proposed: a write-time
   cache, updated on every change, so a ledger never recomputes at load.
   Pushed back: every ledger read is already scoped (one game-day, one
   player-within-a-game-day, Outstanding, Main Account) and computed via a
   single indexed SQL window function — milliseconds at this club's scale,
   not felt-slow. A write-time cache doesn't remove that O(n) cost, it
   moves it to write-time and makes it *conditional*: voiding a row or
   backdating a Deal onto a just-closed game-day changes every downstream
   running balance, so a missed invalidation path silently drifts a
   balance — the worst kind of bug in a money app. Precedent already in
   this schema: `GameDaySummary` IS exactly this snapshot pattern, applied
   deliberately only to an immutable, CLOSED state — not to a live,
   still-being-written-to ledger. Decision (confirmed): leave the
   recompute-at-read architecture as-is; do add one more index anyway
   (`Transaction`, `(game_day, created_at)`, migration
   `0023_transaction_gaming_tran_game_da_9f670a_idx`) — cheap, safe,
   reversible, satisfies `game_day_ledger`'s filter+sort directly from the
   index. No behavior change, no problem it's fixing today — confirmed
   explicitly as "cheap insurance" rather than a response to anything
   measured.

4. **Players table: Deal/Bank indicator columns.** Proposed 3 options
   (inline badges next to name, two icon columns, text-pill chips) with
   ASCII previews; user picked **two small icon columns** (✓/· for Deal
   and Bank, between Name and Balance) over the other two. "Deal" = an
   ACTIVE Stake/Profit Split arrangement specifically (one-off Fixed/
   Transfer deals don't count — confirmed assumption), from
   `GET /deals/profit-split/active/` — broadened from Owner-only to
   Owner-or-Accountant (read-only, informational; the Deal ACTION stays
   Owner-only) since the Players page is shared. "Bank" is just
   `bank_accounts.length > 0`, already in the `/players/` payload.

5. **"Payouts" → "Payout requests" + a pending-count badge.** New
   Owner-only `GET /transactions/pending-payouts-count/` (same
   PENDING_APPROVAL/TRANSFER_FAILED pair `PayoutsView.vue`'s own `pending`
   computed already uses); new tiny `stores/payoutRequests.js` (just the
   count, not the full payout list — that stays `PayoutsView.vue`'s own
   fetch) feeds a superscript badge on the sidebar tab, fetched once at
   shell mount and refreshed after anything that could change it
   (`PayoutsView.vue`'s own `load()`, and a new direct-payout landing
   PENDING).

6. **Auto-approved payouts now name who initiated them.** New
   `TransactionSerializer.recorded_by_name` (resolves
   `recorded_by.get_full_name() or .username`, `select_related` added
   everywhere a Transaction list serializes to avoid an N+1). "Auto-approved"
   badge text → `Auto-<Cashier Name>`, in both `LedgerTable.vue` (every
   ledger that renders through it) and `PayoutsView.vue`'s own hand-rolled
   history row.

7. **Main Account ledger: Payout wasn't showing by default.** Its
   "successful only" default filter checked `status === 'POSTED'` — but a
   PAYOUT transaction never reaches POSTED at all (it goes
   PENDING_APPROVAL → APPROVED), so every successful payout was silently
   excluded from the default view, only visible via "Show all statuses"
   (which then also showed every pending/rejected/failed one — too much
   noise). Fixed: default filter is now POSTED-for-a-deposit OR
   APPROVED-for-a-payout. Also, `PAYMENT_TRANSFER` rows relabeled
   "Deposit" **on this table only** — new `LedgerTable.vue` per-row
   `row.type_label` override (falls back to the shared `TRANSACTION_TYPES`
   label everywhere else this type renders, e.g. the Cashier's own ledger).

8. **Account Code (DVA) pool — new feature.** New `accounts.AccountCode`
   model (`code`, `linked_player` OneToOne-nullable, `created_by`,
   `created_at`; never unlinked once consumed, same never-un-record
   convention as everything else here). New `AccountCodeViewSet`
   (`/api/account-codes/`, list/bulk-create Owner-or-Accountant;
   `available-count` open to every role) — bulk-create takes
   `{"codes": [...]}`, a newline/comma-separated textarea on the Admin
   page, not one-at-a-time (a club stages a batch from its bank at once).
   `gaming.services._assign_next_account_code` (select_for_update inside
   its own atomic block, race-safe) replaces `seat_player`'s old
   `player_fields={'account_code': ..., 'display_name': ...}` path — a new
   player now gets `player_fields={'display_name': ...}` only, and the
   oldest available pool row is consumed automatically; raises
   InvalidStateError (→ 400) if the pool is empty. `AddPlayerModal.vue`'s
   "Account code" text field is gone — checks
   `GET /account-codes/available-count/` on open and disables the New
   Player form with a clear notice when the pool is empty (server-side
   check stays authoritative either way). `AdminView.vue` gets a new
   "Account Codes" section, visible to both roles — every OTHER section on
   that page stays Owner-only via its own `v-if`, so `/admin`'s route
   meta was broadened (OWNER_ONLY_ROLES → BACK_OFFICE_ROLES) without
   actually widening what an Accountant sees there.

Verified: full backend suite green throughout (263 → 268 → 207 gaming-only
after the account-code fixes → confirmed green again after the final round
of changes), `makemigrations --check --dry-run` clean before each of the
two new migrations (`accounts.0008_accountcode`,
`gaming.0023_transaction_gaming_tran_game_da_9f670a_idx`), `npm run build`
clean, and a live curl pass against the `test1` dev tenant (bulk-add
codes → available-count → seat a brand-new player via the real
`/game-days/{id}/players/` endpoint with no account_code in the payload →
confirmed the pool's oldest code was auto-assigned and available-count
dropped → confirmed `recorded_by_name` resolves correctly on a real
transaction) with all throwaway data (player, transaction, seat, both
codes) cleaned up afterward.

### A round of 7 more follow-up requests: DVA fields + upload, live tables, Ledgers/Off-table, RosterDetailView removed, indicator icons, "Left" selection bug, a payout-approval question (2026-09-26)

1. **Account Code fields + CSV/XLS/XLSX upload.** `AccountCode` extended
   with `account_number` (unique) and `account_name`, both required — this
   pool is really a stand-in for Paystack's own pending DVA provisioning
   (real bank-issued dedicated accounts), not just a bare short code.
   Migration needed a one-off default (`''`) since Django can't add a
   NOT NULL field without one — confirmed the `test1` tenant had zero rows
   before writing it, so no real data was ever backfilled with the
   placeholder. `AccountCodeViewSet.create`'s bulk path now takes
   `{"codes": [{"code", "account_number", "account_name"}, ...]}` (was
   bare strings), validates each row, and reports duplicates (against the
   DB or within the same batch) without failing the whole batch. Frontend:
   installed `xlsx` (SheetJS) — NOT from the npm registry (stuck at 0.18.5
   with two unpatched CVEs, prototype pollution + ReDoS, "no fix
   available") but from SheetJS's own CDN tarball
   (`cdn.sheetjs.com/xlsx-0.20.3/...`), their documented safe distribution
   channel; `npm audit` clean. AdminView.vue's Account Codes section is now
   a staging pattern: a manual "+ Add row" 3-field form and a CSV/XLS/XLSX
   file upload (parsed client-side via `XLSX.read`/`sheet_to_json`, header
   names matched case/space/underscore-insensitively against a few likely
   spellings) both feed one `stagedRows` review list, submitted together
   as one batch. `xlsx` is dynamically `import()`-ed only when a file is
   actually picked, so its ~490KB stays its own lazy chunk, never loaded
   just for opening Admin.

2. **Owner Dashboard: live tables summary.** Turned out nothing in this
   schema ever stopped more than one game-day being OPEN at once — one per
   Table, no uniqueness constraint on `GameDay.status` — only the
   dashboard's old single "current game-day" card (and the Cashier's own
   single-table screen) ever assumed there'd be just one. New
   `GameDayViewSet` `?status=` filter; the dashboard's card became a list
   of every open game-day (table name via a `/tables/` fetch, game-day #,
   started time), each "View →" deep-linking to
   `/ledgers/game-days?gameDay=<id>` — a small addition to
   `GameDaysListView.vue` (open that specific game-day and flip to
   whichever page it falls on, instead of always the topmost). Explicitly
   NOT solved here: true concurrent OPERATION — the Cashier's `/game-day`
   screen still only ever works whichever one `gameDay.current` (singular)
   resolves to, regardless of which table the Owner clicked into. This is
   read-only visibility only; flagged, not fixed.

3. **"Game Days" → "Ledgers"**, two sub-pages: Game Days (unchanged
   content) and Off-table (was "Outstanding," moved off Dashboard where it
   landed 2026-09-23). New nested route `/ledgers` (`LedgersLayout.vue` —
   just a small pill sub-nav + `<router-view/>`) with children
   `ledgers/game-days` and `ledgers/off-table`; the flat `/game-days` route
   is gone. `GameDaysListView.vue`'s own now-duplicate `<h1>Game Days</h1>`
   was removed (the parent layout owns the page-level header now).
   `OffTableView.vue` is `DashboardView.vue`'s old Outstanding
   feed-plus-by-player-summary block, carried over as-is except its player
   links now point at `/roster/:id/ledger` (see #4).

4. **RosterDetailView.vue removed — confirmed, not assumed, redundant.**
   Checked what it actually showed against what the Players table's ⋮ menu
   + its two new pages now cover: lifetime balance, credit limit, and the
   old "any game-day's activity" picker are all genuinely redundant now
   (View ledger/Credit limit do exactly this). Two things had no other
   home: the "Receiving bank accounts" list (moved into
   PlayerPayoutView.vue — the one place it actually matters, with a new
   "Manage" link that opens `PlayerBankAccountModal.vue` directly, not
   only as a submit-failure fallback) and the "Gaming account (deposit
   DVA)"/"Chips used today" bits (accepted as a deliberate, minor loss —
   DVA provisioning isn't even live yet, and "chips used today" is
   normally 0 outside a live game-day; a page dedicated to two dead
   numbers isn't worth keeping). Every other `/roster/:id` link in the app
   (MainAccountLedgerView, PayoutsView, DashboardView's old Outstanding)
   now points at `/roster/:id/ledger` instead — clicking a player's name
   in a ledger row goes straight to their actual activity, not a page that
   no longer exists. The Players table's row click is gone entirely (the
   ⋮ menu is the only way in now).

5. **Deal/Bank indicators: icons next to the name, not columns** — direct
   preference against the two-icon-column layout from the previous round.
   🤝 (active Stake/Profit Split arrangement) / 🏦 (bank account on file),
   shown only when true, same positive-condition-only convention as the
   "inactive" badge right next to them. Plain emoji, not hand-drawn inline
   SVG — the app has no real icon system to match (one decorative SVG mark
   on the login page, nothing else), and emoji guarantees correct shape
   rendering everywhere without needing to eyeball custom path geometry
   for something as detailed as a handshake.

6. **"Left" table selection indicator — a real CSS bug, not a missing
   feature.** The selected-state class (`pill--active`) was already being
   applied correctly to a selected departed pill; it just never SHOWED,
   because `.pill--departed` (equal specificity, defined later in the
   stylesheet) was winning the cascade over `.pill--active` on the same
   element. Fixed with an explicit `.pill--departed.pill--active` rule
   (two-class selector always outranks either single-class one, so it
   wins regardless of source order) rather than reordering the existing
   rules, which would've been one edit away from silently breaking again
   the next time someone touched this file.

7. **The ₦600,000-prior-debt / ₦1,000,000-payout scenario — a question,
   answered, nothing built.** See the reply text for the full reasoning;
   short version — the Cashier deliberately never sees a player's lifetime
   debt (CONCEPT.md's "Cashier player-history visibility" rule, unrelated
   to this round), so routing anything over the auto-approval threshold to
   the Owner is the system's ONE intended safety net for exactly this
   case, and it fired correctly here. The real gap: `PayoutsView.vue`'s
   pending-approval row shows only the requested amount, not the player's
   lifetime balance — the Owner reviewing has no way to notice the old
   debt without a separate lookup. Also flagged as a genuine open policy
   question, not a bug: should a payout net against outstanding lifetime
   debt automatically, or stay two separate things (pay the game-day
   winnings in full; the old debt stays a tracked, collectible Outstanding
   item)? Today's system implicitly does the latter. Neither the
   visibility fix nor a policy change was requested or built.
   **Superseded 2026-09-27** — the user came back with a concrete answer to
   the open policy question above (net automatically) and asked for it to
   actually be built; see the dated entry below for what shipped.

Verified: full backend suite green (`python manage.py test gaming
accounts payments`), `makemigrations --check --dry-run` clean before
writing `accounts.0009_accountcode_account_name_accountcode_account_number.py`
by hand, `npm run build` clean (`xlsx` confirmed as its own lazy chunk,
not bundled into AdminView's own), `npm audit` clean on the SheetJS CDN
install, and a live curl pass against the `test1` dev tenant (bulk-add
with the new required fields, in-batch duplicate correctly reported not
fatal, `?status=OPEN` correctly returning the club's one real open
game-day) with all throwaway data cleaned up afterward.

### Payout auto-nets against a prior outstanding balance; Account Codes gets a sample CSV + upload validation; Ledgers sub-menu in the sidebar (2026-09-27)

Follow-up to the ₦600,000-prior-debt/₦1,000,000-payout question above — the
user came back with a concrete policy: net the payout against the player's
lifetime outstanding balance automatically, route only the NET amount
through the ₦500,000 auto-approval threshold, and make the clearing visible
on the ledger rather than silent. Three changes, all backend-verified
(271 pre-existing + 4 new gaming tests, full suite green) and frontend
build-clean:

1. **`Transaction.requested_amount`** (new nullable field, migration
   `gaming.0024_transaction_requested_amount`) — set ONLY when
   `services.initiate_payout` nets a Cashier's request against a prior
   debt; null on every ordinary payout and on `initiate_direct_payout`
   (already lifetime-scoped, nothing to net). `Transaction.amount` is
   always the real, payable-after-netting figure — what actually
   transfers or goes to approval — never silently swapped for the
   requested one without a trace.

2. **`initiate_payout`'s new second cap.** The existing
   `player_game_day_balance` check stays exactly as-is — that's still what
   the Cashier's own request is validated and error-messaged against; the
   Cashier still never sees a lifetime figure, preserving CONCEPT.md's
   "Cashier player-history visibility" rule untouched. AFTER that passes,
   `net_amount = min(requested_amount, max(player_balance(player), 0))` —
   player_balance already nets tonight's win against every prior game-day,
   so this is genuinely just "cap what leaves the bank at what's actually
   left once the old debt is accounted for," not a second independent
   debt-tracking mechanism. Three outcomes: net_amount == requested_amount
   (no prior debt — behavior completely unchanged, requested_amount stays
   null); 0 < net_amount < requested_amount (the special case — a
   Transaction is created for net_amount, requested_amount records the
   original ask, notes spells out what got cleared, and the auto-approval
   threshold is compared against net_amount, not the original request — so
   a ₦1,000,000 ask that nets to ₦400,000 auto-approves even though the
   raw ask was well over threshold); net_amount <= 0 (the old debt alone
   meets or exceeds tonight's win) — no Transaction is created at all, and
   `initiate_payout` raises before ever touching the ledger. The Cashier is
   told nothing is payable right now, deliberately NOT told why (that
   would leak the lifetime figure this whole rule exists to keep hidden
   from them) — pointed at the Owner instead, who already has that
   visibility.

3. **The netting is now visible where it used to be invisible.**
   `TransactionSerializer` gained `requested_amount`; `LedgerTable.vue`
   (used by every ledger view in the app) shows a small note under the
   Type cell — "Requested ₦1,000,000 — ₦600,000 cleared a prior balance" —
   whenever a PAYOUT row carries one; `PayoutsView.vue`'s pending queue
   shows the same note more prominently (a tinted chip, not just a caption)
   since that's the one screen where the Owner is about to act on the net
   figure and most needs to know it isn't the full request. This also
   closes the actual gap identified in the unanswered version of this
   question above — the Owner's approval queue previously showed only the
   raw amount with no lifetime context at all.

Also two smaller, unrelated follow-ups from the same message:

- **Account Codes gets a sample CSV + upload validation.** A real
  `frontend/public/samples/account-codes-sample.csv` (3 example rows,
  correct headers) is now linked next to the upload button — a Vite
  `public/` asset, a plain `<a download>` (not an Artifact — no CSP
  restriction here). File uploads are now scanned row-by-row rather than
  accepted wholesale: a shared `validateRow` helper (used by both the file
  path and the manual "+ Add row" form) rejects any row missing a field,
  or duplicating a code/account-number already in the pool OR already
  staged (including another row earlier in the SAME file, since valid
  rows are staged immediately in file order before the next row is
  checked) — invalid rows are skipped with a per-row reason shown in an
  amber warning list (spreadsheet row number, not array index), while
  every valid row still gets staged rather than the whole upload being
  thrown out over one bad line.
- **The sidebar's "Ledgers" entry now shows its two sub-pages directly**
  (Game Days, Off-table) as an indented, always-visible sub-list under the
  parent tab — `AppShell.vue`'s `tabs` config gained a `children` array
  (currently only on the Ledgers entry), rendered with its own active-
  state styling (a vertical accent rule, not the parent's left-bar+bg
  treatment). `LedgersLayout.vue`'s own in-page pill-tab strip is
  unchanged/left in place — this is additive sidebar chrome, not a
  replacement for it.

**`PlayerDetailView.vue` removed** (`/players/:id`, route name
`player-detail`) — genuinely dead code, confirmed rather than assumed:
`git log` traces it to Phase A's very first Cashier build (`c6103c3`,
before Game Day even had its own working screen), superseded by
`ActiveGameDayView.vue`'s own inline selected-player panel
(`9d2e40e`, "Build the real Active Game-Day working screen") and by
`PlayerBankAccountModal.vue` for the one piece (add-bank-account) that
screen didn't inline itself. Nothing in the app navigated to it — the
router comment claiming "the Payout action-grid button still navigates to
it" was stale; that button calls `ActiveGameDayView.vue`'s own
`onPayoutClick` directly. Same shape of issue as this round's item 4
(`RosterDetailView.vue`), just on the Cashier side rather than
Owner/Accountant, which is why that request didn't happen to catch it.
Two other comments referencing it as if still current (`PlayerBankAccountModal.vue`,
×2) updated to past tense; `LedgerTable.vue`'s own mention is purely
historical (a list of what it replaced back in 2026-09-17) and was left as-is.

### A live migration gap, then two real follow-ups on payout netting (2026-09-27, same day)

After the above was committed, a live 500 on `/game-days/14/players/` and
`/activity/` turned out to be nothing about the netting logic itself — the
real dev DB's `test1` tenant schema had never actually run
`gaming.0024_transaction_requested_amount` (only the ephemeral test-suite
database gets migrated by `manage.py test`; the real tenant needs its own
`tenant_command migrate --schema=test1`, a step this session's verification
habit had only ever exercised via curl/shell, not by actually reloading the
live frontend). Fixed by running that migration for real against `test1`.

Then, live-verifying the auto-approval-on-net behavior surfaced two more
things, both traced to the SAME real transaction (Moses / WWI 12, game-day
14) rather than guessed at:

1. **Not a bug, but a genuinely confusing note.** A pending payout there
   read "Cashier requested ₦1,000,000. ₦400,000 applied to an outstanding
   balance...; ₦600,000 payable" — the user read "net 400,000" out of that,
   flagged it as broken. Traced via direct ledger reconstruction (excluding
   the payout's own contribution to isolate the state at request time):
   today's own game-day balance was genuinely 1,000,000, a real −400,000
   carried in from before today, netting to 600,000 — which correctly
   stayed `PENDING_APPROVAL` (over the ₦500,000 threshold). The system was
   right; the note's wording wasn't clear that the LAST figure is the net,
   not the cleared amount. Fixed: `notes` now says "net ₦{net_amount:,}
   payable" explicitly (services.py); the (now-superseded, see below)
   LedgerTable/PayoutsView captions got the same "net" callout before the
   caption approach itself was replaced.

2. **A real design gap, fixed properly.** Asked directly (AskUserQuestion,
   both answered): (a) should "Payout BBF" (Balance Brought Forward) be a
   new, separate ledger transaction, or the SAME netted payout just
   presented differently? → same one, no new Transaction type — confirmed
   safe because whenever netting actually happens, `net_amount` (already
   stored as the real row's own `amount`) IS mathematically the player's
   lifetime balance immediately before that payout was applied (netting
   only ever binds when `player_balance() < requested`, so
   `min(requested, player_balance()) == player_balance()` in exactly that
   case) — no new field, no double-entry risk, confirmed by the user's own
   worked answer ("a positive prior balance is never added on top — for
   now, no", which the existing `min(...)` formula already guaranteed).
   (b) should the Cashier's own balance display show this net figure too
   (a deliberate, narrow exception to "Cashier only sees today's own
   figures")? → yes, but scoped tightly: ONLY when the selected player has
   a netted payout on record today; every other player/moment is
   completely unaffected.
   Built as pure presentation, zero new backend data:
   - `LedgerTable.vue` (used everywhere, not just the Cashier's page) now
     renders any PAYOUT row with `requested_amount` set as TWO rows — a
     non-voidable, italicized "Payout BBF" line (Amount = requested,
     Balance = the real row's own `amount`, i.e. read a second time) right
     before the real Payout row (rendered completely normally — own
     amount/status/void). Replaces the earlier small under-the-Type-cell
     caption entirely (removed, along with the `showNettedNote` prop that
     gated it off for the Cashier — no longer needed, see (b) above).
   - `ActiveGameDayView.vue`'s hero balance figure: new `displayedBalance`
     computed — if the selected player has a PAYOUT row today with
     `requested_amount` set (most recent one, since `ledgerRows` is
     already most-recent-first), shows THAT row's `amount` instead of
     `selectedPlayer.balance`. Deliberately stays on that figure even
     after the payout is later rejected (voiding only cancels the payout's
     OWN debit — the BBF figure it names doesn't move, doesn't need
     recomputing, and per the user's third explicit requirement must NOT
     silently revert to the raw today-only balance, which would look like
     the older debt never existed).
   Known limitation, not built: the BBF figure is a point-in-time snapshot
   tied to that specific payout transaction — if a player somehow kept
   playing after requesting a payout (via "Rejoin at Seat") and won
   further, the displayed figure wouldn't reflect that later activity.
   Accepted as an edge case given how rare "rejoin after requesting a
   payout" is in practice.

Verified: `PayoutNettingAgainstPriorDebtTests` (4) +
`PayoutAutoApprovalThresholdTests` (3) green after the wording change,
`npm run build` clean, and the real Moses/WWI 12 transaction traced end to
end via direct shell reconstruction (not assumed) before any fix was
written.

### Fixed a real live bug in the "Payout BBF" balance display; BBF line now names its own figure, capped at what was requested (2026-09-27, same day)

Live report right after approving Moses/WWI 12's payout above: the
Cashier's own balance display still read 600,000 instead of 0. Traced
before touching anything — `selectors.player_balance` confirmed the real
backend money math was already correct (genuinely 0 the moment it was
checked); the bug was entirely in `displayedBalance` (ActiveGameDayView.vue,
built earlier the same day): it froze on the payout's own `amount` (Balance
Brought Forward) for EVERY status, when it should only freeze there for a
REJECTED (voided) payout — PENDING_APPROVAL, TRANSFER_FAILED, and APPROVED
all already fully reserve/consume that balance the moment they exist (same
"a pending payout already reduces this figure" convention every other
balance in this app already follows), so the true remaining balance is 0
in all three of those, and only voiding genuinely gives it back. Fixed by
branching on `row.is_voided` instead of showing the frozen figure
unconditionally.

Two more explicit follow-ups landed in the same pass:

1. **The BBF line now names its own amount** — "Payout BBF (-400,000)"
   instead of a bare "Payout BBF" — computed the same way as everywhere
   else (`requested_amount - amount`), added to `expandedRows` as `_cleared`.
2. **When the prior debt is LARGER than what's requested, the BBF figure
   is capped at the request, never the full debt.** This turned out to
   require a real backend behavior change, not just a display fix: that
   case (`net_amount <= 0`) previously raised with NOTHING recorded at
   all — no Transaction, so no data for a BBF line to ever attach to.
   `initiate_payout` now records a ₦0 payout instead, settled immediately
   (APPROVED, approved_by=None) since there's nothing to actually transfer
   — this never reaches a real Paystack call. `requested_amount` is set to
   what was actually asked for, so `cleared` (= requested − 0 = requested)
   is automatically capped at the request by the exact same arithmetic as
   the normal case, with no special-casing needed on the display side.
   Existing test `test_debt_fully_absorbing_winnings_blocks_the_payout_entirely`
   renamed and rewritten (`test_debt_larger_than_winnings_records_a_zero_payout_capped_at_the_request`)
   to match.

Verified: both fixes live-traced against real/throwaway data via direct
shell reconstruction before being called done (not just the unit tests) —
Moses/WWI 12's real txn 106 confirmed `displayedBalance` now computes 0
post-approval; a fresh throwaway player with a ₦1,200,000 prior debt
against a ₦1,000,000 win confirmed the ₦0-payout path records
`requested_amount=1,000,000`, `amount=0`, BBF label
"Payout BBF (-1,000,000)" (capped, not -1,200,000), and the still-real
₦200,000 remainder correctly left outstanding afterward — cleaned up
after. Full backend suite green (275/275), `npm run build` clean.

### A live "still 400,000" report → 2 more Balance spots fixed; new Owner/Floor Manager settings: Cashier payout toggle, minimum player time, track-away-from-table (2026-09-27, same day)

1. **Two more spots showing the stale today-only figure**, same bug class
   as the hero-value fix above, found live: the stats-row's own "Balance"
   tile (`playerBalanceTonight`, today-only sum) and — the one actually
   named "the ledger part" — `LedgerTable.vue`'s own row-level Balance
   column on the real (non-BBF) Payout row, whose `running_balance` is
   inherently today-only by that selector's own scope. Both fixed the same
   way: for a netted, non-voided PAYOUT row, show 0 (mathematically always
   correct once netting has happened and nothing's been voided — see the
   BBF comment). `playerBalanceTonight` was retired outright in favor of
   reusing `displayedBalance` in both places, rather than keeping two
   separately-computed "Balance" figures that could drift again.

2. **`cashier_can_initiate_payout`** (Owner-only, default True) — off
   disables/tooltips the Payout button on ActiveGameDayView.vue for a
   Cashier specifically (an Owner using the same screen is unaffected) AND
   is enforced in `gaming.services.initiate_payout` itself (checked first,
   before any other logic) — the API is reachable directly regardless of
   what the button shows.

3. **`observe_min_player_time` / `min_player_time_minutes`** (both Owner-
   and Floor-Manager-editable, off by default, 240 min/4h default, 30-min
   floor and increments enforced via
   `ClubSettingsSerializer.validate_min_player_time_minutes`) — a player
   can leave the table any time (`leave_table` untouched, no time gate at
   all) but chips can't be RETURNED (CHIPS_IN) until this long has passed
   since `GameDayPlayer.added_at`, unless a Floor Manager PIN overrides it.
   Wired into `record_transaction` as an INDEPENDENT check from the
   pre-existing `require_approval_return_chips` toggle — even when that's
   off (no PIN normally needed), an early return still forces one; if a PIN
   was already resolved by the general check, the same one satisfies both
   (no second prompt). New `MinimumPlayerTimeNotMetError` (a distinguishable
   `AuthorizationError` subclass, same pattern as `TableFullError`'s own
   extra response fields) carries `requires_floor_manager_pin: true` on the
   403 so the frontend can react without string-matching the message:
   `TransactionEntryModal.vue`'s plain-confirm attempt (used when
   `require_approval_return_chips` is off) now catches exactly this signal
   and escalates straight to the real PIN sheet, reusing the same
   `onSubmit` closure, rather than just showing an error with no way to
   actually provide a PIN.

4. **`track_away_from_table` / `away_max_minutes`** (both Owner- and
   Floor-Manager-editable, off by default, 10-min default) — settings
   fields ONLY this round, deliberately not enforced anywhere: no model
   field tracks a player's away time yet, no "player got up"/"player's
   back" action exists on the Cashier screen. Stored now so Settings has a
   stable place for it ahead of that later pass, per explicit instruction.

5. **`ClubSettingsView`'s write permission split** — the first fields on
   `ClubSettings` a Floor Manager can write at all (every `require_approval_*`
   toggle, the payout threshold, and `cashier_can_initiate_payout` all stay
   Owner-only). `FLOOR_MANAGER_EDITABLE_FIELDS` is checked explicitly in
   `patch()` — a Floor Manager whose request mixes in even one Owner-only
   field is rejected outright (nothing partially applied), verified by its
   own test. `ClubSettingsView.vue` gained a new "Floor rules" card
   (outside the Owner-only template block, alongside Tables) for the
   shared pair, and a small Owner-only "Cashier permissions" card for the
   payout toggle.

6. **Newly-seated player auto-focus** (separate small follow-up, same
   message) — `AddPlayerModal.vue`'s two submit paths (existing player,
   new player) now emit the seated player's own id on `added`;
   `ActiveGameDayView.vue`'s `onPlayerAdded` awaits `refreshAll()` then
   sets `selectedPlayerId` to it, so a Cashier lands straight on the
   player they just seated instead of needing a second click.

Verified: 21 new backend tests (`CashierCanInitiatePayoutToggleTests` ×3,
`MinimumPlayerTimeTests` ×8, `ClubSettingsAndTablePermissionsAPITests` +6),
full suite green, `makemigrations --check --dry-run` clean before writing
`gaming.0025_clubsettings_away_max_minutes_and_more` by hand, `npm run
build` clean, migration applied live to the `test1` tenant proactively
this time (via `tenant_command migrate`, not just the test DB) — direct
lesson from this same day's earlier missed-migration live 500.

### Four follow-up requests: BBF off the Main Account ledger, auto-approval scoped to Cashier payouts, Players page N+1 fixed, rake/tip excess check (2026-09-28)

1. **"Payout BBF" no longer renders on the Main Account ledger.** The BBF
   split (see the two entries above) is a fact about a PLAYER's balance —
   it has no meaning on `MainAccountLedgerView`, which tracks real bank
   movement only (no money moves for the BBF line itself). New
   `LedgerTable.vue` prop `showBbfRows` (default `true`, every existing
   player-scoped view unaffected), set `false` on `MainAccountLedgerView`
   — the real Payout row there now shows its own `running_balance` (the
   bank's running balance) like every other row, instead of being forced
   to 0 by the netted-payout override, which only makes sense where
   "Balance" means a player's balance.

2. **Payout auto-approval is now scoped to Cashier-initiated payouts only**,
   per explicit follow-up: "it is only applicable if cashier is allowed to
   initiate a payout in the first place." `initiate_direct_payout`
   (Owner's own payout from the Players page) now always executes
   immediately (`approved_by=operator`, never `PENDING_APPROVAL`,
   `ClubSettings.payout_auto_approve_threshold` never consulted) — approval
   exists to let the Owner sign off on someone ELSE's request; there's no
   one to seek approval from when the Owner initiates it themselves, so
   gating it on a threshold (as it used to) meant an Owner's own large
   payout could sit waiting on the Owner to approve their own action.
   `ClubSettingsView.vue`'s "Payout auto-approval" card is now visually
   nested under "Cashier can initiate a payout" — greyed out with an
   explanatory note when that toggle is off.

3. **Players page was slow — root cause was a genuine N+1**, real even with
   "hardly any data": `PlayerSerializer.get_balance`/`get_chips_used_today`
   each ran their own aggregate DB query per player row (up to ~4 extra
   round-trips per player), and `gaming_account` had no `select_related`.
   New `gaming.selectors.bulk_player_balances`/`bulk_player_game_day_balances`
   (one grouped query for every player on the page); `PlayerViewSet.list`
   now precomputes both once and passes them through serializer context,
   with `PlayerSerializer` falling back to the original per-object selector
   calls only for single-object serialization (retrieve/create/provision),
   where N+1 doesn't apply. Verified live: 11 players costs 14 queries
   total now, flat regardless of player count (was scaling linearly).

4. **Rake/tip excess check** — the mirror image of the existing "chips
   returned can't exceed chips issued" check (2026-09-22/23): adding a RAKE
   or TIP that would push already-returned chips (`chips_in_total`) above
   what's left on the table (`chips_out_total - rake_total - tips_total`,
   recomputed with the new entry included) is now blocked the same way,
   for the same reason — you can't skim more than has actually been
   issued, regardless of which side (CHIPS_IN vs RAKE/TIP) is recorded
   second. Surfaced 6 pre-existing tests (`TipCategoryTests`,
   `RequireApprovalTogglesTests`) that recorded a tip/rake against a
   game-day with zero prior `CHIPS_OUT` — physically nonsensical once this
   constraint exists (nothing to skim from an empty table) — fixed by
   giving those tests a plausible `CHIPS_OUT` first, same pattern
   `ChipsReturnedCannotExceedChipsOutTests` already used.

Verified: 7 new tests (`RakeOrTipCannotPushChipsInOverTheCeilingTests`), 2
new tests on `DirectPayoutTests`, full suite green (299 tests), `npm run
build` clean, live query-count check against the `test1` tenant confirming
the Players page fix.

### Close Game-Day summary's "Chips returned" didn't include rake/tips; Deal history was fetching the whole club's transactions unfiltered (2026-09-28)

1. **"Chips returned" in `CloseGameDayModal.vue`'s close-time summary now
   includes rake and tips**, not just `chips_in_total` — per explicit
   follow-up, rake and tips are chips too (skimmed from play or handed to
   staff), just not returned to a player's own stack.
   `chips_in_total + rake_total + tips_total` replaces the old figure; the
   "Rake / Tips" line right below it is relabeled "— of which" since it's
   now a breakdown of part of that total, not a separate additional one;
   the variance caption simplified from `(out − in − rake − tips)` to
   `(chips out − chips returned)`, same math, now that "chips returned"
   already nets rake/tips in. Left the OTHER two "Chips returned" figures
   alone (`ActiveGameDayView`'s and `GameDaysListView`'s per-player stat
   tiles) — rake/tip are day-level entries with no player attribution, so
   they can't be folded into a single player's own figure; and the live
   chips-caption above the entry form is a different concept (the CHIPS_IN
   ceiling helper), correctly literal already.

2. **Deal history was fetching every deal transaction club-wide on every
   load, unfiltered.** Root cause: `DealTypePickerView.vue` called
   `GET /transactions/?player=<id>`, but `TransactionViewSet` never
   actually filtered by the `player` query param at all — it was silently
   ignored, so the "filter" did nothing and the frontend only filtered by
   TYPE client-side afterward, over the WHOLE club's transaction table.
   This explained all three reported symptoms at once: "Account
   (Amount)/Balance show NaN" (the generic `TransactionSerializer` has no
   `signed_amount`/`running_balance` fields — only `LedgerEntrySerializer`,
   used by the dedicated ledger endpoints, does); "each entry seems to be
   made twice" (a Transfer deal legitimately creates a linked OUT/IN pair
   on two DIFFERENT players — with no player filter, both players' halves
   of every transfer club-wide showed up together); and "slow when there
   is a deal" (pulling the entire club's transaction history over the wire
   on every page load, not just this player's). Fixed with a real
   dedicated endpoint: `GET /transactions/deal-history/?player=<id>`
   (new `selectors.player_deal_history` — `DEAL_HISTORY_TYPES = {WRITE_OFF,
   DEAL_TRANSFER_OUT, DEAL_TRANSFER_IN, PROFIT_SPLIT_STAKE}`, distinct from
   `services.DEAL_TYPES` which governs something unrelated — which
   closed-game-day a Deal may target), filtered server-side by player AND
   type, backed by `LedgerEntrySerializer` for the annotated fields
   LedgerTable needs, running_balance scoped to just these 4 types (same
   pattern as `player_game_day_ledger` scoping to one game-day).
   `DealTypePickerView.vue`'s client-side `DEAL_TYPES` filter is gone
   entirely — the backend is now the single source of truth for what
   counts as a deal.

Verified: 5 new tests (`PlayerDealHistoryTests`), full suite green (304
tests), `npm run build` clean, live-verified against the `test1` tenant
with a throwaway transfer between two players — each player's own history
now shows exactly their own leg (no duplication), real numbers (no NaN),
~0.1s; throwaway data cleaned up afterward.

### Profit-Split stake redesign: full-amount buy-ins, a real "SPA" credit, live chips-room display (2026-09-28)

Explicit follow-up on how a Profit-Split ("stake") deal should affect a
player's buy-in. Root problem found while tracing the existing code: a
stake-covered `CHIPS_OUT` was recorded at the DISCOUNTED amount
(`player_portion`), not what was physically handed to the player — under-
recording `chips_out_total` (the figure the CHIPS_IN ceiling check, the
rake/tip ceiling check, and close-time `chips_variance` all depend on) and
already showing the Cashier a smaller number than they actually issued.

1. **`CHIPS_OUT.amount` is now always the full physical amount**, never
   `player_portion` — chip-count integrity restored regardless of any deal.
2. **`PROFIT_SPLIT_STAKE` is now a real credit** (`selectors.CREDIT_TYPES`,
   was excluded from both DEBIT/CREDIT_TYPES — purely informational
   before). It's what brings the player's balance back down to what they
   actually owe. Linked bidirectionally to its `CHIPS_OUT` via
   `linked_transaction` (same mechanism `record_deal_transfer`'s OUT/IN
   pair already used) — `void_transaction`'s existing linked-pair voiding
   now also covers this pair, so voiding either side voids both instead
   of leaving a stray credit or debit behind.
3. **Labeled "SPA"** in `constants/transactionTypes.js`, per explicit
   instruction — visible on the Cashier's own ledger now, not hidden.
   Superseded an earlier, more complicated direction (attempted mid-session:
   hide the stake entry from the Cashier entirely, show them an inflated
   `chips_limit`) after working through the concrete numbers and finding a
   real disconnect risk between what the Cashier would see and what the
   system would actually allow.
4. **`chips_limit` enforcement itself needed zero code changes** —
   `record_transaction` already checked the player's own portion (via
   `_apply_profit_split_stake`) against their real `chips_limit`, which is
   correct at any stake % and already "reduces back to the real limit"
   automatically once the deal's own cap is exhausted, with no special-
   casing. This was true before this change and remains true after.
5. **New `selectors.chips_room_remaining(player, game_day)`** — a live,
   single "how much more can be issued right now" figure, wired into
   `GameDaySeatedPlayerSerializer` and `ActiveGameDayView.vue`'s credit-
   limit badge (now "X used · room for Y more") and
   `TransactionEntryModal.vue`'s client-side guard (previously computed
   `chips_limit - chips_used_today` locally, which ignores an active deal
   entirely and would warn well before the real limit). Formula:
   `min(L' / (1 − stake%), L' + A')` where `L'` = the player's own
   remaining debt room (`chips_limit` minus their current TRUE net debt)
   and `A'` = the deal's remaining stake cap this period
   (`profit_split_status`). An earlier attempt at this
   (`effective_chips_limit`, since removed) tried to show a single
   inflated `chips_limit` value paired against the existing
   `chips_used_today` as an "X of Y used" badge — worked from a clean
   slate (750k limit/50% stake/1M cap → 1.5M) but broke the moment any
   buy-in had partially consumed the cap, because net debt (X) and gross
   chips issued aren't the same basis except for a single from-scratch
   buy-in. `chips_room_remaining` sidesteps the pairing problem by not
   pairing anything — it's one live number, correct at any point in a
   session, proven by taking exactly the predicted room in a real buy-in
   and landing exactly at the real limit (not over, not short).
   `Player.chips_limit` itself, and what `chips_used_today` means, are
   both completely unchanged.

Verified: 34 tests in `ProfitSplitArrangementTests` (rewrote every
existing assertion that depended on the old discounted-`CHIPS_OUT`
behavior; added linked-transaction pairing/void-cascade tests and
`chips_room_remaining` tests, including one that performs two real
buy-ins and confirms the room figure predicted before each one exactly
matches what the real enforcement allows), full suite green (313 tests),
`npm run build` clean. Live-verified against the `test1` tenant: seated a
player with an active 50%/₦1M-cap arrangement, confirmed the table's
auto-issued default buy-in split correctly (₦500,000 physical / ₦250,000
stake credit / ₦250,000 net debt), a further manual ₦300,000 buy-in split
the same way, and `chips_room_remaining` matched the hand-computed formula
at both points (₦1,000,000, then ₦700,000); throwaway data cleaned up
afterward.

**Follow-up, same day — missed backfill, found by tracing a live game-day.**
The three stake pairs recorded before this redesign (John/WWI 1,
game-day 19) were identified before the change but never migrated: their
`CHIPS_OUT` rows still held the halved amount, and once `PROFIT_SPLIT_STAKE`
became a credit they were discounted twice — John showed −₦500,000 instead
of −₦1,500,000, and the game-day's `chips_out_total` read ₦2.75M instead of
₦3.75M. Data migration `gaming.0026_backfill_profit_split_stake_pairs`
raises each unlinked stake row's `CHIPS_OUT` to the full amount, links the
pair, and voids the stake of any buy-in that was already voided (the old
code never cascaded voids to the then-neutral stake row). Irreversible by
design. Applied to `test1`; John and the chip total now read correctly.
Also: `chips_room_remaining` now always rounds down (it rounded to nearest,
which could advertise ₦1 more than the real gate allows). 5 new tests.

### A credit carried forward is now visible to the Cashier and drawn against first (2026-09-25)

Explicit narrowing of the "Cashier player-history visibility" rule
(CONCEPT.md), prompted by a real case: Liam had a positive balance carried
forward from a previous game-day (the house owed him), but the Cashier's
screen only ever showed tonight's own game-day balance — so he was shown
as starting fresh, his `chips_limit` would have started counting down from
his very first buy-in tonight, and he'd have been pushed toward a cash
payment before the money the house already held for him was ever touched.

The blanket rule only ever needed to hide a carried-forward **debt** — a
carried-forward **credit** was never the thing worth protecting against,
and hiding it was actively harmful. New `selectors.cashier_visible_balance
(player, game_day)` is now the single source for every Cashier-facing
balance figure: a debt from before today still never surfaces (unchanged);
a credit does, and is folded into the figure returned — so it's what
`GameDaySeatedPlayerSerializer.balance`, `chips_used_today`,
`chips_room_remaining`, `accounts.PlayerSerializer`'s Cashier-branch
`balance`/`chips_used_today`, and `record_transaction`'s own `chips_limit`
gate (`gaming/services.py`, the `CHIPS_OUT` branch) all now read instead of
`player_game_day_balance` directly. `chips_room_remaining`'s own formula
also needed a real fix alongside the swap: `remaining_debt_room` was
`chips_limit - current_debt`, which silently discarded a positive balance
instead of adding it to the room; it's now `chips_limit + current_balance`
(signed), which reduces to the same thing whenever the balance is
negative or zero and correctly adds the credit on top of the limit when
it's positive. Once a carried credit is exhausted mid-session the balance
shown can legitimately go negative — that's the night's own activity net
of the credit, not old debt resurfacing, so it's not a re-opening of the
gap the visibility rule exists to close.

No frontend changes needed: `ActiveGameDayView.vue`'s balance hero and
credit-limit badge, and `TransactionEntryModal.vue`'s room-remaining guard,
already read these same serializer fields (wired during the Profit-Split
redesign above) — they inherit the corrected figures automatically.

Verified: 13 new tests (`CashierVisibleCreditTests`) covering the selector
directly, `chips_limit` enforcement with a credit in play (both within and
beyond credit+limit), `chips_room_remaining` before/after a buy-in that
spans the credit into real debt, and both API endpoints (seated-player
list, general Player list) for a Cashier vs. an Owner. Full suite green
(332 tests).

### "One line per action" — drawing down a carried credit gets its own real ledger entry, "Player balance" (2026-09-25, same day)

Follow-up on the entry above: `cashier_visible_balance` draws a carried
credit down correctly, but purely at READ time — nothing recorded that it
happened, so the Cashier's ledger showed only the CHIPS_OUT line with no
explanation for why the balance afterward didn't drop by the full amount.
Per explicit instruction: one line per action, so the buy-in stays exactly
"chips issued," and a second, explicit line — **"Player balance"** — records
how much of it was actually covered by the player's own existing balance.

Implemented as a real linked pair, `PLAYER_BALANCE_IN`/`PLAYER_BALANCE_OUT`,
auto-created by `record_transaction`'s CHIPS_OUT branch, sized at
`min(available carried credit, the player's own share after any stake
deal)`: `PLAYER_BALANCE_IN` is dated tonight (a real `CREDIT_TYPES` row,
labeled "Player balance," visible on the Cashier's own ledger exactly like
"SPA" already is) and is what actually offsets the CHIPS_OUT line;
`PLAYER_BALANCE_OUT` is dateless (`game_day=None`, Outstanding-ledger only
— same convention `record_deal_transfer` already uses), and is what
genuinely draws the credit down so it can't be reapplied to a later buy-in,
tonight or on a future night. Verified with worked numbers that this can't
double-count against the existing read-time blend: the OUT leg's debit and
the IN leg's credit net to zero on the player's lifetime total, so
`player_prior_balance` correctly reflects what's left afterward — the two
mechanisms (real ledger line + live blend for not-yet-applied credit)
compose without conflict.

Real-world complication this surfaced: `Transaction.linked_transaction` is
strictly one-to-one, and a stake-covered buy-in already uses that slot on
its `CHIPS_OUT` row to point at its `PROFIT_SPLIT_STAKE` credit — it can't
also point at a `PLAYER_BALANCE_IN` row when both apply to the same buy-in.
Resolved with a second, plain (non-unique) FK, `source_buy_in`, set only on
`PLAYER_BALANCE_IN`, pointing back at its `CHIPS_OUT` — `linked_transaction`
stays reserved for true, mutual pairs (Deals Transfer, stake↔buy-in,
Player-balance IN↔OUT). `void_transaction` was generalized from voiding a
single linked partner to a small recursive walk across all three
relationships (`linked_transaction`, `source_buy_in`, and its reverse,
`balance_applications`) — voiding ANY row in a connected group (the buy-in,
its stake credit, its Player-balance pair) now voids the whole group,
verified from every entry point, including the combined case where a single
buy-in has both a stake credit and a Player-balance credit at once.

No frontend changes needed — `PLAYER_BALANCE_IN` is a real `Transaction`
row, so it appears in the ledger feed and renders through the existing
generic `TRANSACTION_TYPES`-driven row rendering (`LedgerTable.vue`) like
any other type; only a label/tone entry was added to
`constants/transactionTypes.js`. `PLAYER_BALANCE_OUT` never reaches any
game-day-scoped ledger by construction (dateless), not by any masking rule.

Verified: 10 new tests (`PlayerBalanceLedgerLineTests`) — pair creation and
sizing (full credit coverage, partial/capped coverage, capped against the
player's own share when a stake deal is also active), progressive draw-down
across two buy-ins in one night, the OUT leg's absence from any game-day
ledger, the Cashier-facing ledger endpoint showing both lines, and void
cascade from every entry point (the buy-in, the Player-balance credit
itself, and the combined stake+Player-balance case). New migration
`gaming.0027_transaction_source_buy_in_alter_transaction_type`, applied to
`test1`. Full suite green.

### The Cashier's chips-limit badge collapses to one figure, "Available now" (2026-09-26)

Follow-up: even after "SPA" became a visible, honestly-labeled ledger line
(2026-09-28 redesign above), the Cashier still couldn't tell how many chips
a player could actually take at any moment. The badge paired
`chips_used_today` against `chips_room_remaining` ("₦250,000 used · room for
₦1,000,000 more"), but with a Profit-Split deal active, part of what was
issued came from the house's own stake — `chips_used_today` (the player's
own net debt) and the gross chips handed out don't share a basis, so the
pairing invited a comparison that never quite added up, and it partially
revealed that a deal existed at all. An earlier attempt (showing an inflated
credit limit paired against the same "used" figure) was tried and reverted
during the original redesign for the identical reason — see that section
above.

Resolved by removing the pairing rather than fixing the arithmetic: the
Cashier now sees exactly **one** number, **"Available now"** —
`chips_room_remaining` on its own, unpaired. The credit limit, `chips_used_today`,
and the deal's terms (stake %, cap, remaining cap) are hidden from the
Cashier entirely, on-screen and in the rejection message; the Owner and
Accountant still see the real credit limit via the Roster screen. The "SPA"
and "Player balance" ledger lines stay visible, so the Cashier's own ledger
still adds up — only the two *summary* figures (limit, used) are hidden, not
the underlying entries. No change to the underlying math:
`chips_room_remaining` already correctly accounted for the credit limit, the
deal's remaining cap, and any carried-forward credit (2026-09-25 above) —
this is a presentation change only.

- `ActiveGameDayView.vue`'s badge: `Credit limit: {used} used · room for
  {remaining} more` → `Available now: {remaining}`.
- `TransactionEntryModal.vue`: the inline hint and the over-limit warning
  reworded to name only the available figure; `exceedsChipsLimit` renamed
  `exceedsAvailable` (same `chips_room_remaining` comparison, unchanged).
- `record_transaction`'s CHIPS_OUT rejection message no longer names the
  credit limit or "debt after this issuance" — it names only
  `chips_room_remaining`, matching what's on screen.

Verified: new test (`test_rejection_names_only_the_available_figure_not_the_limit_or_debt`)
asserts the rejection message contains the room figure and neither "limit"
nor "debt". Full suite green, `npm run build` clean.

### Five-phase batch: Cashier seating/chips, per-game deal caps, Owner placeholders, Activity log, one form-validation style (2026-10-02)

A large batch of follow-ups from live testing, implemented as five phases.
**All five phases are complete, tested, and built clean.** Migrations
`gaming.0028`–`0031` applied to `test1`.

**Phase 1 — Cashier seating and chips friction.**
- `ClubSettings.auto_issue_buy_in_on_seating` (migration `0028`, default
  **off**) gates `seat_player`'s old always-on default-buy-in CHIPS_OUT.
  Toggle lives in the Settings screen's "Cashier permissions" card.
- `TransactionEntryModal.vue` pre-fills the Issue Chips amount from
  `gameDay.current.buy_in_amount` (falling back to ₦500,000) via a new
  `defaultAmount` prop, so the first buy-in is a one-tap manual entry
  instead of relying on the automation.
- The "Unassigned" pill row on `ActiveGameDayView.vue` is removed.
  `AddPlayerModal.vue`'s "+ New Player" button now POSTs straight to
  `/players/` (registers only, no seating) instead of going through
  `seat_player`; `PlayerViewSet.create` (`accounts/views.py`) auto-assigns
  the next `AccountCode` when none is given, mirroring
  `_assign_next_account_code`. The Existing-player picker now excludes only
  players who already hold a seat number or left — a seated-but-unassigned
  player still shows up needing a seat.
- `AppShell.vue`: the Cashier's Close Game-Day / Activity log / Log out are
  collapsed into one dropdown under the avatar (`RowActionsMenu.vue` grew a
  `trigger` slot + `align` prop for this). Every other role is unchanged.
- Tests: `AutoIssueBuyInOnSeatingTests`, a seat-an-unassigned-player
  regression, `PlayerViewSet.create` auto-assign tests.

**Phase 2 — Profit-Split stake cap, per game instead of per wall-clock period.**
`ProfitSplitArrangement.ResetCadence`'s Daily/Weekly/Monthly are replaced
by a single `PER_GAME` (`ONE_OFF` unchanged) — migration `0029` (schema) +
`0030` (data backfill, rewrites any existing Daily/Weekly/Monthly row to
`PER_GAME`). The cap now refills when a new game-day opens;
`periods_elapsed`/`max_resets` ("number of games," renamed from "number of
resets") count distinct game-days the arrangement saw stake activity on,
not calendar periods — an empty night doesn't consume one. `game_day` is
threaded through `profit_split_status`/`_apply_profit_split_stake`/
`chips_room_remaining`. End-condition priority also changed, per explicit
instruction: **total value → end date → number of games** (was date →
resets → value) — whichever is hit first is reported.
`DealProfitSplitView.vue`: "Cap per period" → "Cap per game", the Resets
select loses Daily/Weekly/Monthly, "Number of resets" → "Number of games",
field order matches the new priority. Tests: cap-refills-on-new-game-day,
games-played-not-periods, empty-night-doesn't-count, priority-order.

**Phase 3 — Owner placeholders (content pending from the Owner).**
`DashboardView.vue` gets an Owner-only "Deals ROI" stat card showing "—"
(no backend field yet). `LedgersLayout.vue`/`AppShell.vue` gain a third,
Owner-only "Deals" entry under Ledgers → `LedgersDealsView.vue`, a plain
"Details to follow" placeholder at `/ledgers/deals`.

**Phase 4 — Activity log.** New `gaming.models.ActivityLog` (migration
`0031`) — append-only, one row per staff action (chips/payments/rake/tips,
voids, seat/leave/move, open/close game-day, payout request/approve/reject,
deal created/ended, credit-limit change, settings/table change, staff
created, password/PIN reset, account codes added, player registered,
login). **Lives in `gaming`, not `accounts`**, even though several entries
originate in `accounts.views` — `accounts` is in both `SHARED_APPS` and
`TENANT_APPS` (see settings/base.py), so a hard FK from an `accounts` model
into `gaming` (GameDay/Transaction) fails to migrate against the public
schema, which has no `gaming` tables at all. `gaming.activity.log_activity`
is the one place that writes a row, and it no-ops outright when
`connection.schema_name` is the public schema (covers the handful of
`accounts.views` call sites reachable from a public-schema login).
`gaming.selectors.visible_activity(user)` is the one place that scopes
reads: Owner sees everything; Accountant and Floor Manager see every
Cashier's entries plus their own; Cashier sees only their own — filtered on
`actor_role`, a snapshot at write time, not a live join (a promoted Cashier's
old entries still read as Cashier entries).
`GET /activity-log/` (`accounts/views.py`, `ActivityLogView` +
`LimitOffsetPagination`, the only paginated endpoint in the app — a
deliberate, scoped exception, not a global pagination change) takes
`?actor=`/`?action=`/`?date_from=`/`?date_to=`. Frontend:
`components/shared/ActivityLogList.vue` (filters + table, actor dropdown
Owner-only since `StaffUserViewSet.list` is Owner-only), mounted inside
`AdminView.vue` for Owner/Accountant, and behind a new `/activity` route
(`views/shared/ActivityLogView.vue`) for the Floor Manager's sidebar tab and
the Cashier's avatar-menu entry.
Tests: `ActivityLogTests` (18) — model/helper, the public-schema no-op
(mocks `gaming.activity.connection`), the full visibility matrix including
the snapshot-vs-live-role case, one service-call test per action category,
and API scoping/filtering.

**Phase 5 — one form-validation style across the site. COMPLETE.**
A site-wide audit found ~4 inconsistent validation styles across 22 forms
(no shared error-reading, six different ad-hoc variants for reading a DRF
error, some forms with no client-side validation at all). New shared
pieces: `utils/apiError.js`'s `readApiError(err)` → `{ message, fields }`
(handles `detail`, field arrays, `non_field_errors`, and AdminView's bulk
`errors` array — the one place every form now reads a failed response);
`composables/useFormValidation.js` (rule factories `required`/`minValue`/
`maxValue`/`maxPct`/`minPct`/`digits`/`minLength`, plus `touched`/`errors`/
`isValid`/`formError`/`touch`/`touchAll`/`applyServerErrors`); new global
CSS in `common.css` (`.input--invalid`, `.field-error`, `.form-error`).
Confirmed with the user: Save stays **disabled** until the form is valid
(not just revealing errors on a disabled-free submit); every migrated
`<form>` gets `novalidate` so no browser validation bubbles sneak in
alongside the custom ones.

Migrated: `DealProfitSplitView.vue` (+ live house-stake-%/custom-%
validation, per the Phase 2 instruction), `DealFixedView.vue`,
`DealTransferView.vue`, `TransactionEntryModal.vue`, `AddPlayerModal.vue`,
`BankAccountFields.vue`, `useAuthorizerConfirm.js`/`usePlainConfirm.js`
(their PIN-sheet error used to be `detail`-only — a real bug, now fixed),
`CreditLimitModal.vue`, `PlayerBankAccountModal.vue`, `VoidEntryModal.vue`,
`RejectPayoutModal.vue`, `PlayerPayoutView.vue` (was the one form with no
disabled-submit guard at all — now has one), `LoginView.vue`/`stores/auth.js`,
`MasseuseListView.vue`, `ClubSettingsView.vue` (table edit, min player
time, away time, payout threshold, FX rate — each field-level validated;
`editForm`/`newRate` are plain refs reassigned wholesale rather than
stable reactive objects, so each tracked field gets its own get/set
`computed` for `useFormValidation` to bind to; the toggle switches keep
their toast-only pattern but now read the message via `readApiError`),
`AdminView.vue` (create-staff, staff password reset, create-other-staff,
create-Floor-Manager, Floor-Manager PIN reset — all five folded into the
shared pattern; the Account Codes staging form keeps its own
`validateRow`/staged-rows flow since that's pre-submit client-side staging
logic, not a single-submission form, but its final batch-submit error
reads through `readApiError` as a fallback). The remaining toast-only row
actions — `ActiveGameDayView.vue`'s move/rejoin/payout/leave-without-chips,
`PayoutsView.vue`'s approve, `DashboardView.vue`'s open-game-day — now read
their catch-block message via `readApiError` instead of reaching into
`err.response?.data?.detail` by hand.

`StartGameDayModal.vue` and `CloseGameDayModal.vue`/`useCloseGameDay.js`
were reviewed and left as-is — both already disable their submit until
valid and don't exhibit the error-reading bug (their actual submit errors
surface through the already-fixed `useAuthorizerConfirm`/`usePlainConfirm`).
`TransactionEntryModal.vue`'s distinctive "turn the whole amount box red"
styling was kept rather than reshaped to the plain `.field-error` look —
functionally equivalent, and a good fit for its money-entry UI
specifically.

Verified: full backend suite green (372 tests), `npm run build` clean
after every batch, including the final one.

### Cashier menu/modal fixes, account-code validation, Main Account move, SPA In, Deals ledger (2026-10-02, in progress)

Second round of live-testing follow-ups. **Work through this one step at a
time, top to bottom: re-read a step before starting it, tick it here once
it's verified, and don't start the next step until then.** If context is
cleared mid-way, resume from the first unticked box. Each step lists the
files it touches and how to verify it.

Conventions that apply to every step:
- Forms use `useFormValidation` + `readApiError` (see the previous entry).
- Backend tests: `cd backend && source venv/bin/activate && python manage.py
  test gaming accounts payments --keepdb`, run in the background, **one run
  at a time** (two concurrent `--keepdb` runs corrupt the test DB).
- Migrations: also apply to the dev tenant with
  `python manage.py tenant_command migrate --schema=test1 gaming`.
- Frontend: `cd frontend && npm run build` must be clean.
- Commit only when the user says so.

#### Phase 1 — Cashier UI fixes (frontend only)

- [x] **1a. Avatar menu: open on hover/focus, stay on the page.**
  `components/shared/RowActionsMenu.vue`: new `openOn` prop (`'click'`
  default, so the Players ⋮ menu is unchanged; `'hover'`). Hover mode:
  `mouseenter`/`focusin` opens, `mouseleave`/`focusout` closes after
  ~150ms (lets the pointer cross the gap). Tap/click still toggles — the
  Cashier is on a touch tablet with no hover. Click-outside stays.
  Clipping cause: `.menu-pop` is `right: 0` by default and `align="left"`
  switches it to `left: 0`, anchoring a 160px menu to the ~30px avatar's
  left edge so it spills off the right of the page. Fix: the avatar uses
  the default right anchor (menu grows leftward into the page).
  `components/layout/AppShell.vue` (~:197-204): pass `open-on="hover"`, drop
  `align="left"`. Verify: build; Players ⋮ menu still click-only.
  **Done** — `RowActionsMenu.vue` gained `openOn` ('click'/'hover'),
  `pointerenter`/`pointerleave`(`pointerType==='mouse'` only, so touch taps
  don't fire it)/`focusin`/`focusout` handlers, a 150ms close-delay timer
  so the pointer can cross the trigger→menu gap, and an "open grace" guard
  (400ms) so a touch tap's own focus-then-click sequence doesn't
  immediately re-toggle the menu shut. `AppShell.vue` now passes
  `open-on="hover"` and no `align` (defaults to `'right'`, growing
  leftward). `RosterListView.vue`'s ⋮ menu passes neither prop —
  unaffected. Build clean.
- [x] **1b. Close Game-Day: Cancel on every branch, click-outside cancels.**
  `components/shared/CloseGameDayModal.vue` has four branches: blocked
  (only a "Close" button → becomes Cancel), discrepancy (has Cancel),
  rake-confirm ("Go back" steps back inside the modal — keep it, add
  Cancel beside it), default (has Cancel). Add `@click.self` on `.overlay`
  to emit close, ignored while a submit is in flight. No modal in the app
  closes on a backdrop click today; apply the same one-line handler to
  the other overlay modals too (per the user's answer to question 4
  below).
  **Done** — all four `CloseGameDayModal.vue` branches now have a working
  Cancel (blocked branch's "Close" renamed; rake-confirm branch gained a
  Cancel next to "Go back"); `.overlay` gained `@click.self="cancel"`
  (`cancel()` is a full reset, safe in every branch — the actual close
  POST happens in the separately-stacked `AuthorizerConfirmModal`, which
  covers the full viewport with its own overlay, so this one is never
  clickable mid-submit). **Correction to the research**:
  `CreditLimitModal.vue` already had `@click.self="emit('close')")` — one
  modal did have the pattern, just not the three I'd named as the
  comparison set. Applied `@click.self` (guarded by each modal's own
  `submitting`/`deactivating` ref where one exists, otherwise
  unconditional since no async submit happens before the trigger function
  itself resets the state) to every other overlay in the app:
  `StartGameDayModal.vue`, `AddPlayerModal.vue`, `PlainConfirmModal.vue`,
  `VoidEntryModal.vue`, `RejectPayoutModal.vue`, `AuthorizerConfirmModal.vue`,
  `PlayerBankAccountModal.vue`, `TransactionEntryModal.vue`,
  `AppShell.vue`'s logout-confirm, `DealTransferView.vue`'s
  change-recipient confirm, `DealProfitSplitView.vue`'s end-arrangement
  confirm, and `ActiveGameDayView.vue`'s four inline overlays (payment
  picker, leave-with-chips prompt, move-seat picker, rejoin-seat picker).
  Build clean.
- [x] **1c. Activity log: a way back for the Cashier.**
  `views/shared/ActivityLogView.vue`: `back-btn` ("← Game-day" →
  `/game-day`), Cashier only — Floor Manager/Owner reach it from their
  sidebar. Same `back-btn` markup/CSS as `views/accountant/PlayerPayoutView.vue`.
  **Done.** Build clean. **Phase 1 complete.**

#### Phase 2 — Account codes: account number exactly 10 digits, unique

- [x] **2a. Backend.** `backend/accounts/views.py` `AccountCodeViewSet.create`
  bulk loop (~:372-379): after the required-fields check, reject
  `account_number` not matching `^\d{10}$` with
  `"{label}: account number must be exactly 10 digits."` (same plain-string
  `errors` format as the loop's other errors). Uniqueness is already
  enforced there (in-batch + against the DB) — keep it. Also add a
  `RegexValidator` to `AccountCode.account_number`
  (`backend/accounts/models.py:159`) for the single-row create path
  (`bulk_create` skips model validators, so the view check is the real
  one). Migration for the validator. Tests in `AccountCodeAPITests`
  (`backend/accounts/tests.py` ~:306): 9 digits, 11 digits, non-digits.
  Check test1's existing codes against the rule and report any that fail.
  **Done** — migration `accounts/0010_alter_accountcode_account_number.py`,
  applied to test1. 2 new tests (bulk + single-row path), both green; full
  `AccountCodeAPITests` (7) green. **test1 has 3 pre-existing codes that
  fail the new rule** (`123456789`, `123456790`, `123456791` — 9 digits
  each): the rule is enforced on new codes only, nothing retroactive runs
  against them, so they stay as-is unless the user asks to fix them.
- [x] **2b. Frontend.** `views/owner/AdminView.vue` `validateRow()`: same
  10-digit check, before the duplicate checks. Covers both the "+ Add
  row" form and file uploads. **Done.** Build clean. **Phase 2 complete**
  (full backend suite run pending, see wrap-up).

#### Phase 3 — Main Account moves under Ledgers (frontend only)

- [x] **3.** `router/index.js`: Main Account becomes a `ledgers` child at
  `/ledgers/main-account` (name `ledgers-main-account`, Owner-only); keep
  `/main-account` as a redirect. `views/accountant/LedgersLayout.vue`
  `ALL_TABS` and `AppShell.vue`'s Ledgers `children`: add it (`ownerOnly`),
  order Game Days, Off-table, Deals, Main Account. Remove its top-level
  sidebar entry in `AppShell.vue` (~:96-104). `views/owner/MainAccountLedgerView.vue`:
  drop any page header that duplicates the tab bar, otherwise unchanged.
  ("No second sub-menu inside Ledgers pages" is already true everywhere —
  nothing to do for that request.)
  **Done** — old `main-account` route now `{ path: 'main-account',
  redirect: '/ledgers/main-account' }`; `MainAccountLedgerView.vue` had its
  own `<h1>Main Account</h1>` + subtitle + their CSS removed (matching
  `GameDaysListView.vue`'s own precedent, confirmed by that file's own
  comment — it already dropped its header the same way when it moved
  under `LedgersLayout` on 2026-09-26). Build clean; no other file
  referenced the old `/main-account` path or route name.

#### Phase 4 — SPA In: the house's share taken at cash-out (backend core)

Today the house's stake is only taken at buy-in (`_apply_profit_split_stake`
→ a linked `PROFIT_SPLIT_STAKE` "SPA" credit). The CHIPS_IN path has no
profit-split logic, and `ProfitSplitArrangement`'s payout fields
(`payout_basis`, `payout_split_method`, `custom_ratio_pct`, `fixed_amount`,
`fixed_offset`) are stored but never used.

- [x] **4a. Model + type.** New `Transaction.Type.PROFIT_SPLIT_RETURN`
  (label "SPA In"), migration. A **debit** in `selectors.DEBIT_TYPES`: it
  reduces what the club owes the player, so the later payout of the
  player's balance automatically sends only their share — no payout-code
  change needed. Remove the "configuration only" scope note from the
  `ProfitSplitArrangement` docstring.
  **Done** — migration `gaming/migrations/0032_alter_transaction_type.py`,
  applied to test1.
- [x] **4b. Math + recording.** New `_compute_profit_split_return(player,
  game_day, amount)` beside `_apply_profit_split_stake` in
  `backend/gaming/services.py`, returning `(house_portion, arrangement)`.
  New selector `selectors.profit_split_return_progress(arrangement,
  player, game_day)` gives it the night's running totals (this player's
  buy-ins tonight, chips returned before this one, SPA In already taken
  tonight against this arrangement) — kept in `selectors.py` rather than
  reaching into that module's private `_sum_amount` from `services.py`.
  In `record_transaction`'s CHIPS_IN branch: the CHIPS_IN row keeps the
  **full** amount; if the house share > 0, a linked `PROFIT_SPLIT_RETURN`
  row is created (`channel=DEAL`, FK'd to the arrangement, paired via
  `linked_transaction` — that slot is never otherwise used on a CHIPS_IN
  row, so no conflict with the CHIPS_OUT side's own use of it for SPA Out).
  **Math — confirmed with the user via a worked example** (buy-in
  ₦500,000; deal stake 40%, capped at ₦100,000/game, i.e. the house
  actually covers ₦100,000/20% tonight; ₦800,000 returned):
  - split base: After buy-in (default) = max(returned − bought-in, 0) for
    the night = ₦300,000 here; Before buy-in = the whole amount returned
    = ₦800,000.
  - house share: Ratio by stake = split base × the arrangement's WRITTEN
    `house_stake_pct` ÷ 100 — 40% × ₦300,000 = **₦120,000**, NOT the
    smaller share actually covered after the cap (20%). House percentage =
    split base × `custom_ratio_pct` ÷ 100. Fixed = `fixed_amount`, but
    only once the split base exceeds `fixed_offset` — a threshold, not a
    subtraction; a blank offset means 0.
  - capped at the split base, rounded to whole Naira; a "payout off" deal
    is stored as House percentage at 0%, so the share comes out as 0 with
    no special case.
  - partial cash-outs: the target is computed against the night's running
    total (including the one being recorded), then whatever
    `PROFIT_SPLIT_RETURN` has already been taken tonight is subtracted off
    — confirmed two partial returns total the same as one full return
    would (test below).
- [x] **4c. Wiring.** Void cascade needed no code change — the existing
  recursive `_void` already follows `linked_transaction`, and since the
  CHIPS_IN/SPA-In pairing uses that same field the same way the
  CHIPS_OUT/SPA-Out pairing does, voiding a cash-out already voids its SPA
  In too (test added). No separate Activity log entry for the SPA In row
  itself, matching the existing precedent — the buy-in side's SPA Out
  never got one either; the CHIPS_IN's own log entry is what's already
  there. `frontend/src/constants/transactionTypes.js`: new
  `PROFIT_SPLIT_RETURN` entry (`physicalCount: false`, `amountTone:
  'debit'`, label "SPA In"); today's `PROFIT_SPLIT_STAKE` label renamed
  "SPA" → "SPA Out" per the user's confirmation (question 3). No other
  frontend file hardcoded the old "SPA" label.
- [x] **4d. Tests.** New `ProfitSplitReturnTests` (9 tests) in
  `backend/gaming/tests.py`: the worked example, Before-buy-in basis,
  House-percentage method, Fixed method (both sides of the threshold),
  a losing night taking no cut, partial cash-outs totaling the same as
  one full return, no-arrangement no-cut, "payout off" stored as 0% taking
  no cut, and the void cascade. (A dedicated "payout amount after SPA In"
  test was folded into the worked-example test's balance assertion rather
  than kept separate — `player_game_day_balance` is exactly the figure a
  payout caps against, so asserting it there already covers the claim.)
  All 9 green, plus the existing 42 `ProfitSplitArrangementTests` still
  green (no regression). Migrated test1. **Live check on test1 — still to
  do, see wrap-up.**

#### Phase 5 — Ledgers → Deals performance page (depends on Phase 4)

- [x] **5a. Backend.** Selectors in `backend/gaming/selectors.py` + Owner-only
  (`IsOwner`) endpoints:
  - `GET /ledgers/deals/`: one row per game-day with any SPA or SPA In
    activity — Date, Stake (total SPA), ROI (total SPA In), Net (Stake −
    ROI, can be negative).
  - `GET /ledgers/deals/<game_day_id>/`: one row per player × arrangement
    that night — Player, Chips (total CHIPS_OUT), Deal ID, Stake/Split,
    SPA, Cash-out (total CHIPS_IN), ROI (total SPA In). Split shows the %
    for either ratio method, ₦ for Fixed, "—" when payout is off.
  Tests for both.
  **Done**, with one naming correction: the actual routes are
  `/api/deals/ledger/` and `/api/deals/ledger/<game_day_id>/` (grouped with
  the other `deals/*` endpoints in `gaming/urls.py`, not
  `/ledgers/deals/*`, which is the FRONTEND route for the page itself —
  the two aren't meant to share a path). New `selectors.deals_ledger_summary()`/
  `deals_ledger_detail(game_day)`, `views.DealsLedgerView`/
  `DealsLedgerDetailView`, `serializers.DealsLedgerSummaryRowSerializer`/
  `DealsLedgerDetailRowSerializer`. The "Stake/Split" column's raw figures
  (`house_stake_pct`, `payout_split_method`, `custom_ratio_pct`,
  `fixed_amount`) are returned as-is rather than pre-formatted into a
  string — matches this codebase's existing convention
  (`ProfitSplitArrangementSerializer` does the same; the frontend already
  has a `PAYOUT_METHOD_LABEL` map in `DealProfitSplitView.vue` to reuse).
  **Interpretation flagged for review**: the original spec's single
  "Stake / Split" column header reads as two values in one cell — Stake
  (the deal's buy-in-side `house_stake_pct`) and Split (the payout-side
  term) — rather than one value; built that way, easy to adjust if meant
  differently. New `DealsLedgerTests` (7 tests: summary excludes a
  game-day with no Profit Split activity, Stake/ROI/Net figures, detail
  row figures, detail for a quiet game-day is empty, Accountant and
  Cashier both forbidden). Also added `selectors.dashboard_deals_roi()`
  for 5c below, with its own test.
- [x] **5b. Frontend.** `views/accountant/LedgersDealsView.vue` copies
  `GameDaysListView.vue`'s layout: summary table, click a row → detail
  table inline below, same scroll-into-view and 5-per-page pagination.
  Deal ID shown as `PS-<id>`; clicking it opens a summary pop-up (no
  navigation). The status card markup in
  `views/owner/deals/DealProfitSplitView.vue` moves into a shared
  `components/shared/ProfitSplitSummary.vue` used by both.
  **Done.** `ProfitSplitSummary.vue` takes a `status` prop (same shape
  both `GET /deals/profit-split/{player_id}/` and the new
  `GET /deals/profit-split/arrangement/{id}/` return) and an optional
  `showEndButton` (off by default — ending an arrangement stays
  `DealProfitSplitView.vue`'s own action; the pop-up is read-only). Its
  badge reads the arrangement's own `is_active` (ACTIVE/ENDED) rather than
  being hardcoded "ACTIVE", since the ledger's pop-up can reference a
  since-ended arrangement, unlike `DealProfitSplitView.vue` which only
  ever shows a player's current one. New backend endpoint
  `GET /deals/profit-split/arrangement/<id>/` (view
  `ProfitSplitArrangementStatusView`) was needed for this — the existing
  `GET /deals/profit-split/<player_id>/` only ever looks up a player's
  CURRENT active arrangement and returns `null` otherwise, which breaks
  for a ledger row referencing a past, already-replaced one; 2 new tests.
  `DealProfitSplitView.vue` shrank from 11.88kB to 9.43kB after the
  extraction, confirming the card's markup/CSS/labels (`PAYOUT_BASIS_LABEL`/
  `PAYOUT_METHOD_LABEL`, now dead there) moved rather than duplicated.
  `LedgersDealsView.vue`'s own Deal-ID pop-up is a plain centered dialog
  (not a full modal component) since it's read-only with no form. Build
  clean; backend test suite run pending, see wrap-up.
- [x] **5c. Dashboard card** (per question 5): fill the Owner-only "Deals
  ROI" card in `views/accountant/DashboardView.vue` with total SPA In this
  month − total SPA Out this month (non-voided), from a small selector.
  **Done** — card now shows `totals.deals_roi_this_month`, colored via the
  existing `money--pos`/`money--neg` convention already used by the two
  stat cards above it (positive = net gain, negative = net spend so far).
  Build clean.

#### Wrap-up

- [x] CONCEPT.md: SPA In, Main Account's new home. Mark this entry complete.
  Full backend suite + `npm run build` one final time.
  **Done.** CONCEPT.md: new "SPA In" paragraph under "Chips limit" (with
  the full worked-example confirmation), and a new "Owner's Ledgers
  section, revised 2026-10-02" paragraph covering the Main Account move
  and the new Deals ledger/dashboard card. Full backend suite: **392/392
  green** (383 after Phase 4 + 2 new `ProfitSplitArrangementStatusView`
  tests + 7 `DealsLedgerTests`). `npm run build` clean. Migrations applied
  to test1 throughout (`accounts.0010`, `gaming.0032`). **Live-checked on
  test1's real dev DB** (isolated test player/opponent/game-day, cleaned
  up after): a 40%-stake/₦100k-cap deal with a ₦500k buy-in and a ₦800k
  cash-out produced SPA Out ₦100,000 and SPA In ₦120,000 exactly as the
  worked example predicts, `player_game_day_balance` came out to
  ₦280,000, the two rows linked both directions, the Deals ledger
  summary/detail selectors reported the right figures, and voiding the
  cash-out correctly voided its SPA In too. Also live-checked over HTTP
  against the running dev server: `GET /api/deals/ledger/` and
  `GET /api/dashboard/` both return real figures from test1's existing
  data, and the account-code bulk-add endpoint correctly accepts a
  10-digit number while rejecting a 9-digit one with the expected message.
  **This entire second-round batch (Phases 1–5) is now complete.**

#### Questions (answers recorded here before Phase 4 starts)

1. Payout terms, confirmed against a worked example (buy-in ₦500k, deal
   stake 40% capped at ₦100k/game, ₦800k returned):
   - **Basis:** After buy-in = the cut applies to profit only, max(C − B,
     0) (₦300k; nothing on a losing night). Before buy-in = the cut
     applies to the whole return, C (₦800k).
   - **Ratio: according to stake** = the **deal's written house stake %**
     (40% → ₦120k on ₦300k), NOT the share actually covered after the cap.
   - **Ratio: house percentage** = `custom_ratio_pct` of the amount.
   - **Fixed** = `fixed_amount` when the amount exceeds `fixed_offset`
     (see 2).
   The 4b math above is updated to match.
2. Fixed + off-set: house takes `fixed_amount` whenever the amount exceeds
   the off-set? → **Yes — off-set is a threshold.**
3. Rename today's buy-in "SPA" to "SPA Out"? → **Yes, rename to "SPA Out".**
4. Click-outside closes every modal, or only Close Game-Day? → **Every
   modal** (ignored while a submit is in flight).
5. Fill the dashboard "Deals ROI" card now? → **Yes: total SPA In this
   month minus total SPA Out this month** (the house's net gain — note
   this is the opposite sign of the Deals ledger's Net column, which is
   Stake − ROI per the original request).

### Deals ROI/rake month-crossing attribution; Deals ledger Game-day column + corrected detail headers (2026-10-02, same day)

Follow-up after confirming the "Deals ROI" dashboard card is in fact total
SPA In − total SPA Out for the month (it was — verified against
`selectors.dashboard_deals_roi`).

- [x] **Month-crossing fix.** Both `dashboard_deals_roi` and
  `total_rake_this_month` scoped "this month" by each transaction's own
  `created_at` — so a game-day that opened last month but posted a SPA
  In/Out or RAKE entry after midnight this month would wrongly count
  toward this month instead of staying with the night it belongs to.
  **Done** — both now filter by `game_day__started_at__gte=month_start`
  instead. Rewrote `test_total_rake_this_month_only_counts_this_calendar_month`
  to cover a crossing game-day explicitly (started last month, rake
  entry's own `created_at` forced into this month, excluded from this
  month's total); added
  `test_dashboard_deals_roi_excludes_a_crossing_game_days_activity_from_the_wrong_month`
  alongside it for the ROI card. Full `gaming`/`accounts`/`payments`
  suite green.
- [x] **Deals ledger — Game-day column + sub-heading.** Added a "Game-day"
  column (showing `#<number>`) after Date in the summary table, and a
  "Game-Day #N" heading above the detail table — same sub-heading
  convention as Ledgers → Game Days' own detail panel (`GameDaysListView.vue`'s
  `.detail-head`/`<h2>`). **Done.**
- [x] **Deals ledger detail table — corrected SPA In/Out labels + new ROI
  column.** The detail table's "SPA (₦)" and "ROI" headers were
  mislabeled relative to what they actually show — confirmed against
  `deals_ledger_detail`'s own docstring and `DealsLedgerTests`' fixture
  comments (`spa` = SPA Out/stake total, `roi` = SPA In/return total).
  Relabeled "SPA (₦)" → **"SPA Out"** and "ROI" → **"SPA In"** (matching
  the data already in those columns, not swapped), then added a genuinely
  new final **"ROI"** column = SPA In − SPA Out per player/arrangement,
  same sign convention as the dashboard's own "Deals ROI" card (`rowRoi()`
  in `LedgersDealsView.vue`, `money--pos`/`money--neg` colored). **Done.**
  `npm run build` clean.
- [x] **LedgersLayout.vue's header now follows the open sub-page, not a
  fixed "Ledgers."** The user deliberately deleted the in-page sub-tab
  strip (redundant with the sidebar's own Ledgers children) — found as an
  unstaged local change; confirmed deliberate, so cleaned up its now-dead
  script (`route`/`auth`/`computed` imports, the `ALL_TABS` array) and
  dangling CSS (`.sub-tabs`, `.sub-tab:hover` with no base `.sub-tab` left
  to style) rather than leaving residue. Separately, the page's `<h1>` and
  description were still hardcoded to "Ledgers" / "Game-day activity, and
  everything recorded off the table." regardless of which child page was
  open — accurate back when there were only two children, stale once Deals
  and Main Account joined. **Done** — a small `PAGES` lookup keyed by
  `route.name` now drives both: titles match AppShell.vue's own Ledgers
  sidebar labels exactly (Game Days / Off-table / Deals / Main Account),
  descriptions summarize each ledger's own scope per CONCEPT.md's four-
  ledgers section. `npm run build` clean.

### Discard an empty game-day instead of closing it (2026-10-03)

User request: a game-day with nothing in it shouldn't need the regular close
checks, and shouldn't be saved at all. Rules confirmed with the user:
seated players with no chips issued still count as empty; one player issued
chips who returned exactly that amount, with no payment of any kind (SPA is
not a payment), counts as empty; anyone can discard. Voided entries were not
addressed by the user, so any void disqualifies (a void is audit trail) —
flagged to the user.

- [x] **Backend.** `selectors.game_day_is_discardable` (open game-day; no
  entries, or one player's chips out == chips in with only their automatic
  SPA/Player-balance pairs; no voids). `services.discard_empty_game_day`
  locks the game-day row, re-checks under the lock, deletes its entries plus
  the dateless PLAYER_BALANCE_OUT halves of any carried credit drawn, deletes
  the game-day (seats/FX rates cascade; Activity log links SET_NULL), and logs
  a new `DISCARD_GAME_DAY` action (migration `gaming.0033`, choices only).
  `POST /game-days/{id}/discard/` (any authenticated role); close-preview
  gains `can_discard`. `GameDayViewSet.get_object` now returns a plain
  "no longer exists — may have been discarded on another device" 404.
  16 new `DiscardEmptyGameDayTests`.
- [x] **Frontend.** `useCloseGameDay.discard()`; `CloseGameDayModal` shows a
  "Discard Game-Day #N?" branch ahead of every close check when
  `can_discard`, no PIN; on a refusal it reloads the preview so the dialog
  falls back to the normal close. Activity log filter gains the new action.
  `npm run build` clean. Migration applied to test1; live-checked there
  (opened #3, discarded it; existing #2 with real activity correctly not
  discardable).

### Platform updates: Phases 1-2 (2026-12-12)

Owner's list of 16 changes, built one phase at a time (plan: items 3/4/5/6/9/11/12
in Phase 1; 8/13/14/15 in Phase 2; portal, feature plans, analytics, multi-game and
encryption are Phases 3-4).

- [x] **Phase 1 (committed `c80ab2e`).** Settings refetch on focus/mount (web); "Others" tip
  (note required); `POST /auth/change-password/` + UI on web/mobile; Owner "Payment received"
  outside a game-day (no PIN); unique active player names + idempotent create
  (`Idempotency-Key`), `report_duplicate_players` command (run it before migrating
  `accounts.0011`); editable account codes, locked once the player has a payment.
- [x] **8 Cashier PINs.** A cashier's password must be 4-6 digits (create, Owner reset, self
  change); other roles keep 8+ char passwords. Existing cashiers get `must_set_pin` (data
  migration `accounts.0012`) and see a forced "Set your PIN" dialog on web; the old password stops
  working once changed. Lockout after 5 failures for 15 minutes (Owner "Unlock"), plus a
  30/minute per-IP login throttle (the `auth` scope existed but was never applied).
- [x] **14 Club receiving banks.** `ClubBankAccount` + `/club-bank-accounts/` (read: any staff,
  write: Owner; deleting a used account deactivates it). `Transaction.received_into` required for
  Transfer/POS once an active matching account exists. Settings section (verified via Paystack
  using `BankAccountFields`), pickers in the entry modal, Payment received modal and the mobile
  Payment received sheet. **Not done:** managing banks from the mobile Settings screen, and
  per-bank totals on the game-day close summary.
- [x] **13 Several codes per player.** FK instead of one-to-one; `POST /players/{id}/link-account-code/`
  (Owner/Accountant); search matches any code; the edit lock is now per code. Paystack deposits
  record `account_code` by matching the receiving account number (`metadata.receiver_account_number`
  or `authorization.receiver_bank_account_number`) - best effort, **unverified against a real
  webhook payload**.
- [x] **15 Slow network.** Web top progress bar + "Slow connection" note (axios in-flight counter +
  router chunk loading), offline toast, silent 15s game-day poll, idle prefetch of route chunks;
  mobile equivalent (`NetworkIndicator`); GZip middleware. **Not done:** service worker/PWA
  (needs `vite-plugin-pwa`), skeleton screens, Railway region (ops).
- Tests: accounts/gaming/payments suites; mobile `tsc` and web `vite build` clean.

## Platform updates: Phase 3 (2026-12-12)
Built: platform portal (Django admin on the public schema), club provisioning via Celery, suspension, per-club plans/features, nightly stats rollup. Not built: PostHog/Sentry client analytics (needs a key and a privacy decision), a Vue portal, per-club Paystack keys (Phase 4, with encryption), wildcard subdomains and a mobile club-code field. Railway needs a running Celery worker (and beat, for stats) and the pre-deploy command `python manage.py migrate_schemas`.

## 3. Design decisions

- **Owner/Accountant/Platform-Admin frontend: same Vue app** as Cashier, with role-gated routes+nav (mirrors how Leyyow Affiliates admin is structured — one app, many roles) — not a separate app/build. Cashier's own stores/axios setup already generalize cleanly for this.
- **New, distinct style guide** for Owner/Accountant/Platform-Admin surfaces — not reused from the Cashier's frozen "Ledger Slate" `tokens.css`, and not from Leyyow Affiliates' tokens either. Build it fresh via the `design` skill when Phase B starts, the same process the Cashier surfaces went through.
- **Platform Admin's Integration Settings screen lives in the same Vue app**, not Django's built-in `/admin/` panel — chosen explicitly over that alternative for auth/UX consistency.
- **Deployment target**: not yet decided (Railway, matching Leyyow Affiliates, is the likely default — confirm before Phase E).

## Phase 4 — item 7: several games on one night (2026-12-12)

Built: one game-day per table (several open at once), a Cashier works one game (picks it after login: `GET /game-days/open-games/`, `POST /game-days/{id}/work-here/`), one live poker seat per player per night, nightly credit limit for poker only, non-poker buy-ins from the player's own money, `move_between_tables` (source Cashier records, destination Cashier accepts or sends back; destination can't close with an unconfirmed arrival), `card_number` on players, Owner-editable game kind / chip set in Settings, `multi_table` plan feature. Web: "Choose your game", game bar + switcher, "Move to Table", arrivals banner. Mobile: types only (it lists every open game-day already).

Not done: no UI to edit a player's card number (the field is in the API and matched by search); no "Record payment" shortcut on the short-balance error; item 16 (encryption) is still to build.

## Cashier sessions, takeover and the idle lock (2026-12-13)

Built: a Cashier has one live session (a `sid` in the token; a login on another device asks "continue here?" when the first holds a game, and taking over keeps the game); an idle screen lock on the Cashier's web screen (PIN unlocks, game kept; Owner sets the minutes in Settings, 0 = off); game picks, switches and leaving recorded in the Activity log.

Not done: shift handover counts between cashiers on one table; the lock on mobile (mobile is Owner-only); a "locked" entry in the Activity log.

## One Cashier per game, and shift handover (2026-12-13)

Built: club setting `one_cashier_per_game` (Settings → Cashier permissions; off by default, so clubs keep several Cashiers per game). When on, a Cashier who picks a game another Cashier has a live session on is told who has it; the game frees up when that Cashier logs out or their session goes quiet for 10 minutes; the chooser shows "Ali is working this". The server enforces it (row-locked, so two picks at once can't both win). Migration gaming 0043.

**Not built, kept for when a client asks — shift handover with counts:**
- A *shift record* per Cashier per game (who, from/to, opening and closing chip count, who agreed).
- "End my shift" shows expected figures (chips out/in, cash, transfers, float); the outgoing Cashier counts the chips and enters the number; the system shows the difference.
- The incoming Cashier accepts, or disputes (flags it for the Owner/Floor Manager). Accepted closing count becomes the next shift's opening count. Same accept / send-back pattern as "Move to another table".
- Game-day close shows a per-shift breakdown; if a shift is still open at close, it ends automatically.
- Open points: a "waiting for next Cashier" state; reports that total a game-day must stay correct.
- Size: medium-large (new model, services, two screens, per-shift figures at close, many new tests). The lock above is the small first step; the setting would grow into "one at a time + handover counts".
