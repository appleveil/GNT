<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useGameDayStore } from '@/stores/gameDay'
import { useClubSettingsStore } from '@/stores/clubSettings'
import { usePayoutRequestsStore } from '@/stores/payoutRequests'
import { useCloseGameDay } from '@/composables/useCloseGameDay'
import RowActionsMenu from '@/components/shared/RowActionsMenu.vue'
import { useNetworkActivity } from '@/composables/useNetworkActivity'
import ChangePasswordModal from '@/components/shared/ChangePasswordModal.vue'
import LockScreen from '@/components/shared/LockScreen.vue'
import { useIdleLock } from '@/composables/useIdleLock'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const gameDay = useGameDayStore()
const clubSettings = useClubSettingsStore()
const payoutRequests = usePayoutRequestsStore()
const { openConfirm: onCloseGameDay } = useCloseGameDay()
const { busy: networkBusy, slow: networkSlow } = useNetworkActivity()

// Refetch shared state when the tab/window regains focus (2026-12-12), so a
// setting or game-day change made on another device (e.g. the mobile app)
// shows up without a full reload.
function refreshShared() {
  if (document.visibilityState !== 'visible') return
  gameDay.fetchCurrent().catch(() => {})
  clubSettings.fetchCurrent().catch(() => {})
  if (auth.isOwner) payoutRequests.fetchPendingCount()
}

// Light background poll so a game-day opened/closed on another device shows up
// (2026-12-12). Silent: no spinner/toast, and it pauses while the tab is hidden.
const POLL_MS = 15000
let pollTimer = null

// Warm every page chunk once the browser is idle, so moving between screens on a
// slow connection doesn't wait on a download (2026-12-12).
function prefetchRoutes() {
  const idle = window.requestIdleCallback || (fn => setTimeout(fn, 2000))
  idle(() => {
    for (const r of router.getRoutes()) {
      const comp = r.components?.default
      if (typeof comp === 'function' && !comp.__prefetched) {
        comp.__prefetched = true
        comp().catch(() => {})
      }
    }
  })
}

// Idle screen lock — Cashier only; the Owner sets the minutes in Settings (0 = off).
const { locked: screenLocked, unlock: unlockScreen } = useIdleLock(
  computed(() => clubSettings.current?.idle_lock_minutes),
  computed(() => auth.isCashier),
)

onMounted(() => {
  prefetchRoutes()
  pollTimer = setInterval(() => {
    if (document.visibilityState === 'visible') gameDay.fetchCurrent({ silent: true })
  }, POLL_MS)
  gameDay.fetchCurrent()
  clubSettings.fetchCurrent()
  if (auth.isOwner) payoutRequests.fetchPendingCount()
  document.addEventListener('visibilitychange', refreshShared)
  window.addEventListener('focus', refreshShared)
})

onBeforeUnmount(() => {
  clearInterval(pollTimer)
  document.removeEventListener('visibilitychange', refreshShared)
  window.removeEventListener('focus', refreshShared)
})

// "Close Game-Day" lives here, next to the status pill it acts on — was a
// small link buried at the bottom of the Cashier's ledger, easy to lose
// track of. Only Cashier/Owner can actually close one (gaming.views'
// GameDayViewSet.close: "Cashier, Owner, or a Floor Manager PIN" — Floor
// Manager's own PIN path isn't wired into any frontend button yet, and
// Accountant is read-only), so the button is gated the same way rather
// than shown to every role that merely sees the status pill. Added
// 2026-09-21, see the Cashier layout wireframe review this came out of.
const canCloseGameDay = computed(() => ['CASHIER', 'OWNER'].includes(auth.user?.role))

// The game-day status pill only means something on the screen that actually
// works a game-day — the Cashier's live view (route 'game-day', which Owner
// can also reach per router/index.js's comment on why that route stays
// unrestricted). Everywhere else (Dashboard, Payouts, Admin, ...) it was
// showing in every role's topbar regardless of what they were looking at;
// narrowed 2026-09-23 per the lo-fi nav review.
const showGameDayStatus = computed(() => route.name === 'game-day')

const initial = computed(() => (auth.user?.fullName || '?').trim().charAt(0).toUpperCase())

// The game-day's own date wasn't shown anywhere in the app at all — added
// into the status pill itself (2026-09-22, per the Cashier layout review)
// rather than a separate element, so every "which game-day am I in" fact
// (number, date, status) reads from the one pill everyone already checks.
// `started_at` was already on GameDaySerializer — no backend change needed.
const gameDayDate = computed(() => {
  if (!gameDay.current?.started_at) return ''
  return new Date(gameDay.current.started_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
})

// Cashier has exactly one screen (Game Day) as of 2026-09-14 — no tab bar
// needed to navigate between one thing. Accountant gets the Phase B
// back-office nav (2026-09-14); Owner gets those same 3 plus its own
// Payouts/Main Account/Admin/Settings (Phase C, 2026-09-14) — "everything
// Accountant has, plus." Outstanding was its own 4th base tab until
// 2026-09-23, when its whole page was folded into Dashboard and this tab
// (and the standalone route) were retired — then un-retired 2026-09-26 as
// /ledgers/off-table (renamed "Off-table"), a child of the renamed
// "Ledgers" tab rather than its own base tab again. Deals was its own
// Owner tab the same way from 2026-09-23 to 2026-09-24, when it was
// retired too — Deal is
// now one of the Players table's own ⋮ actions instead of a separate
// player-picker page.
const tabs = computed(() => {
  const role = auth.user?.role
  if (role === 'CASHIER') return []
  if (role === 'FLOOR_MANAGER') {
    return [
      { name: 'masseuses', label: 'Masseuses', path: '/masseuses' },
      ...(clubSettings.featureOn('activity_log') ? [{ name: 'activity-log', label: 'Activity log', path: '/activity' }] : []),
      { name: 'club-settings', label: 'Settings', path: '/settings' },
    ]
  }
  const base = [
    { name: 'dashboard', label: 'Dashboard', path: '/dashboard' },
    // "Game Days" renamed "Ledgers" 2026-09-26 — path points at the parent
    // /ledgers (redirects to its Game Days child); isActive's own
    // startsWith(tab.path + '/') check below already covers both
    // /ledgers/game-days and /ledgers/off-table since both sit under it.
    // `children` added 2026-09-27 so the sidebar itself shows both
    // sub-pages, not just LedgersLayout.vue's own in-page pill strip —
    // rendered indented directly under the parent row, see mainTabs below.
    {
      name: 'ledgers', label: 'Ledgers', path: '/ledgers',
      children: [
        { name: 'ledgers-game-days', label: 'Game Days', path: '/ledgers/game-days' },
        { name: 'ledgers-off-table', label: 'Off-table', path: '/ledgers/off-table' },
        // Both Owner-only, added/moved 2026-10-02 — see LedgersDealsView.vue
        // and MainAccountLedgerView.vue. Main Account moved in from its own
        // top-level tab (per explicit request) — it's no longer listed
        // separately below.
        ...(role === 'OWNER' ? [
          ...(clubSettings.featureOn('deals') ? [{ name: 'ledgers-deals', label: 'Deals', path: '/ledgers/deals' }] : []),
          { name: 'ledgers-main-account', label: 'Main Account', path: '/ledgers/main-account' },
        ] : []),
      ],
    },
    { name: 'roster', label: 'Players', path: '/roster' },
  ]
  if (role === 'OWNER') {
    base.push(
      { name: 'payouts', label: 'Payout requests', path: '/payouts' },
      { name: 'admin', label: 'Admin', path: '/admin' },
      { name: 'club-settings', label: 'Settings', path: '/settings' },
    )
  } else if (role === 'ACCOUNTANT') {
    // Admin route broadened 2026-09-25 (was Owner-only) so the Accountant
    // can reach its new Account Codes section — every other section on
    // that page still checks auth.isOwner itself, so this tab shows the
    // Accountant a much shorter page than it shows the Owner.
    base.push({ name: 'admin', label: 'Admin', path: '/admin' })
  }
  return base
})

// Settings is visually pinned to the bottom of the sidebar (2026-09-23 hi-fi
// pass, per the lo-fi nav review sketch) — everything else in `tabs` renders
// in its declared order above a spacer, Settings renders on its own below
// it. Splitting the one `tabs` array here (rather than changing what tabs()
// returns) keeps isActive/tabs a single source of truth for both the sidebar
// and anything else that reads it later.
const mainTabs = computed(() => tabs.value.filter(t => t.name !== 'club-settings'))
const settingsTab = computed(() => tabs.value.find(t => t.name === 'club-settings'))

// Was a generic "LPC Cashier"/"LPC Owner"/... role label — both the
// original sketch and the lo-fi wireframe review used "Cashier Name" here
// instead, i.e. WHO is logged in, not a repeated app/role brand (the
// role is already legible from the accent color and the tab bar). Fixed
// 2026-09-21 for every role, not just Cashier, to keep "one shared
// system" actually consistent rather than fixing it in one place only.
const brand = computed(() => auth.user?.fullName || 'LPC')

function isActive(tab) {
  return route.path === tab.path || route.path.startsWith(tab.path + '/')
}
function isChildActive(child) {
  return route.name === child.name
}

// Logging out never closes a game-day (it just ends this browser session —
// the game-day itself stays open for whoever logs back in, or another
// device). That's easy to mistake for "wrapping up the night," so a
// still-open game-day gets one confirmation step first. Added 2026-09-22.
const logoutConfirmOpen = ref(false)
const changePasswordOpen = ref(false)
function onLogoutClick() {
  if (gameDay.isOpen) logoutConfirmOpen.value = true
  else doLogout()
}
function onCancelLogout() {
  logoutConfirmOpen.value = false
}
async function doLogout() {
  logoutConfirmOpen.value = false
  await auth.logout()
  router.push('/login')
}

// Cashier avatar menu (added 2026-10-02) — the Cashier has no sidebar
// (tabs() returns [] for that role above), so Close Game-Day, Activity log
// and Log out used to all sit loose in the topbar. Collapsed into one menu
// under the avatar to declutter it; every other role is unaffected (they
// still get the plain avatar + Log out, since they have a sidebar for
// everything else). Close Game-Day only appears while one is open, same
// condition as the old standalone button.
const cashierMenuItems = computed(() => {
  const items = []
  if (gameDay.isOpen && canCloseGameDay.value) items.push({ key: 'close-game-day', label: 'Close Game-Day' })
  if (clubSettings.featureOn('activity_log')) items.push({ key: 'activity-log', label: 'Activity log' })
  items.push({ key: 'change-password', label: 'Change password' })
  items.push({ key: 'logout', label: 'Log out' })
  return items
})
function onCashierMenuSelect(key) {
  if (key === 'close-game-day') onCloseGameDay()
  else if (key === 'activity-log') router.push('/activity')
  else if (key === 'change-password') changePasswordOpen.value = true
  else if (key === 'logout') onLogoutClick()
}
</script>

<template>
  <div class="stage">
    <div class="canvas">
      <div class="shell">
        <div v-if="networkBusy" class="net-bar" role="progressbar" aria-label="Loading"><span /></div>
        <div v-if="networkSlow" class="net-slow">Slow connection — still working…</div>
        <header class="topbar">
          <div class="brand">{{ brand }}</div>
          <div class="spacer" />
          <template v-if="showGameDayStatus">
            <div v-if="gameDay.isOpen" class="status-pill">
              <span class="status-dot" />
              Game-Day #{{ gameDay.current.number }}<template v-if="gameDayDate"> · {{ gameDayDate }}</template> · OPEN
            </div>
            <div v-else class="status-pill status-pill--closed">No game-day open</div>
            <button
              v-if="gameDay.isOpen && canCloseGameDay && auth.user?.role !== 'CASHIER'" class="close-gd-btn"
              type="button" @click="onCloseGameDay"
            >Close Game-Day</button>
          </template>
          <RowActionsMenu
            v-if="auth.user?.role === 'CASHIER'" :items="cashierMenuItems" open-on="hover"
            @select="onCashierMenuSelect"
          >
            <template #trigger="{ toggle }">
              <button class="avatar avatar--menu" type="button" :title="auth.user?.fullName" @click="toggle">
                {{ initial }}
              </button>
            </template>
          </RowActionsMenu>
          <div v-else class="user" :title="auth.user?.fullName">
            <div class="avatar">{{ initial }}</div>
            <button class="logout" type="button" @click="changePasswordOpen = true">Change password</button>
            <button class="logout" type="button" @click="onLogoutClick">Log out</button>
          </div>
        </header>

        <div class="below-topbar">
          <nav v-if="tabs.length" class="sidebar">
            <template v-for="tab in mainTabs" :key="tab.name">
              <RouterLink
                :to="tab.path" class="side-tab" :class="{ 'side-tab--active': isActive(tab) }"
              >
                {{ tab.label }}
                <sup v-if="tab.name === 'payouts' && payoutRequests.pendingCount > 0" class="tab-badge">{{ payoutRequests.pendingCount }}</sup>
              </RouterLink>
              <div v-if="tab.children" class="side-subtabs">
                <RouterLink
                  v-for="child in tab.children" :key="child.name" :to="child.path"
                  class="side-subtab" :class="{ 'side-subtab--active': isChildActive(child) }"
                >{{ child.label }}</RouterLink>
              </div>
            </template>
            <div class="sidebar-spacer" />
            <RouterLink
              v-if="settingsTab" :to="settingsTab.path"
              class="side-tab side-tab--settings" :class="{ 'side-tab--active': isActive(settingsTab) }"
            >
              {{ settingsTab.label }}
            </RouterLink>
          </nav>

          <main class="content">
            <router-view />
          </main>
        </div>
      </div>
    </div>

    <LockScreen v-if="screenLocked && auth.isCashier" @unlocked="unlockScreen" @sign-out="unlockScreen(); doLogout()" />

    <!-- Logout while a game-day is open — see onLogoutClick's own comment. -->
    <ChangePasswordModal
      :open="changePasswordOpen || auth.mustSetPin" :forced="auth.mustSetPin"
      @close="changePasswordOpen = false" @changed="auth.setMustSetPin(false)"
    />
    <div v-if="logoutConfirmOpen" class="overlay" @click.self="onCancelLogout">
      <div class="dialog card">
        <div class="eyebrow">Log out with Game-Day #{{ gameDay.current?.number }} still open?</div>
        <p class="muted">Logging out doesn't close the game-day — it stays open for whoever logs back in.</p>
        <div class="actions">
          <button class="btn btn--secondary" type="button" @click="onCancelLogout">Cancel</button>
          <button class="btn btn--primary" type="button" @click="doLogout">Log Out</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* Three layers, matching the Ledger Directions review artifact's own
   page chrome, carried into the real app at the user's explicit
   request (2026-09-21) — not just the screens inside it:
     .stage  — the dark page background, full viewport (--stage)
     .canvas — a pale (--bg) mat/frame, FIXED width (1166px, matching
               the review artifact's own app width — not a responsive
               max-width)
     .shell  — the app's own structural frame, same pale tone as the
               canvas (its job is the rounded/shadowed edge, not a
               color change) — topbar is explicitly white so it still
               reads as a distinct bar; page content stays on the pale
               tone, and it's up to each screen which of its own
               sections (if any) go white — see ActiveGameDayView's
               .screen-frame for the "only some sections are boxed
               white" treatment the user asked for on the Cashier page.
   Every role shares this same frame — only --accent differs. */
.stage {
  /* Was min-height — a box that can only grow taller than the viewport
     never actually triggers .content's own overflow-y:auto below, so the
     whole document scrolled (topbar and tabbar included) instead of just
     the content between them. height (capped, not floored) plus the
     overflow:hidden already here is what makes .content the one scrolling
     region, so the topbar and tabbar stay put. Fixed 2026-09-23. */
  height: 100vh;
  background: var(--stage);
  display: flex;
  max-width: 1180px;
  margin: 0 auto;
  overflow: hidden;
  border: 1px solid #22252A;
}
.canvas {
  flex: 1;
  min-width: 0;
  max-width: 100%;
  margin: 0 auto;
  background: var(--bg);
  display: flex;
}
.net-bar { position: absolute; top: 0; left: 0; right: 0; height: 3px; overflow: hidden; z-index: 60; background: transparent; }
.net-bar span { display: block; height: 100%; width: 40%; background: var(--accent, #2563eb); border-radius: 2px; animation: net-slide 1.1s ease-in-out infinite; }
@keyframes net-slide { 0% { transform: translateX(-100%); } 100% { transform: translateX(260%); } }
.net-slow { background: #fff6e0; color: #7a5a00; font-size: 12px; text-align: center; padding: 4px 8px; }
.shell {
  position: relative;
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg);
  /* Square top corners (where the topbar sits) — bottom stays rounded. */
  border-radius: 0 0 16px 16px;
  box-shadow: var(--shadow-md);
  overflow: hidden;
}
.topbar {
  height: 72px;
  flex-shrink: 0;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  padding: 0 20px 0 24px;
  gap: 16px;
}
.brand {
  font-family: var(--font-display);
  font-size: 19px;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--text-primary);
}
.spacer { flex-grow: 1; }
/* A colored-ledger-tab shape (accent-left-border + asymmetric radius),
   not a plain neutral pill — this is the one place every role's own
   accent color is on screen at all times, so it's worth it actually
   reading as "your" color rather than a faint tint. Revised 2026-09-21,
   see the Ledger Directions review artifact this mirrors. */
.status-pill {
  display: flex;
  align-items: center;
  gap: 8px;
  background: var(--accent-bg);
  border-left: 4px solid var(--accent);
  border-radius: 6px 20px 20px 6px;
  padding: 8px 16px 8px 12px;
  font-size: 13px;
  font-weight: 600;
  color: var(--accent-text);
}
.status-pill--closed {
  background: var(--bg);
  border-left-color: var(--border-strong);
  color: var(--text-tertiary);
  font-weight: 500;
}
.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--accent);
}
.close-gd-btn {
  height: 34px;
  padding: 0 14px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  background: var(--surface);
  font-family: var(--font-sans);
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-secondary);
  cursor: pointer;
  white-space: nowrap;
}
.close-gd-btn:hover { border-color: var(--accent); color: var(--accent-text); }
.user {
  display: flex;
  align-items: center;
  gap: 12px;
}
.avatar {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  background: var(--accent);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-weight: 700;
}
/* The Cashier's avatar doubles as RowActionsMenu's trigger (added
   2026-10-02) — a <button>, not the plain <div> above, so it needs its
   own border/cursor reset to still look exactly like the plain avatar. */
.avatar--menu { border: none; cursor: pointer; font-family: var(--font-sans); }
.logout {
  border: none;
  background: none;
  font-family: var(--font-sans);
  font-size: 13px;
  font-weight: 600;
  color: var(--text-secondary);
  cursor: pointer;
}
.logout:hover { color: var(--text-primary); }

/* Below the topbar: sidebar + content, side by side — replaces the old
   bottom .tabbar (2026-09-23 hi-fi pass, per the lo-fi nav review sketch:
   a left sidebar reads as the desktop back-office pattern Accountant/Owner/
   Floor Manager actually are, vs. the bottom tab strip that made more sense
   for Cashier's touch tablet — which never had a tab bar to begin with,
   tabs.length === 0 for that role either way). min-height: 0 is load-bearing
   here — without it a flex child ignores its parent's height and .content's
   own overflow-y:auto below never actually triggers. */
.below-topbar {
  flex-grow: 1;
  min-height: 0;
  display: flex;
}
.sidebar {
  width: 208px;
  flex-shrink: 0;
  background: var(--surface);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  padding: 20px 0;
  overflow-y: auto;
}
.side-tab {
  padding: 12px 24px;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--text-secondary);
  text-decoration: none;
  position: relative;
}
.side-tab:hover { color: var(--text-primary); }
.tab-badge {
  display: inline-block;
  min-width: 16px;
  height: 16px;
  padding: 0 4px;
  margin-left: 5px;
  border-radius: 8px;
  background: var(--danger);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  line-height: 16px;
  text-align: center;
  font-variant-numeric: tabular-nums;
  vertical-align: super;
}
.side-tab--active {
  font-weight: 700;
  color: var(--accent-text);
  background: var(--accent-bg);
}
.side-tab--active::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 3px;
  background: var(--accent);
}
.side-subtabs { display: flex; flex-direction: column; padding-bottom: 6px; }
.side-subtab {
  padding: 8px 24px 8px 40px;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-tertiary);
  text-decoration: none;
  position: relative;
}
.side-subtab::before {
  content: '';
  position: absolute;
  left: 26px;
  top: 0;
  bottom: 0;
  width: 1px;
  background: var(--border);
}
.side-subtab:hover { color: var(--text-primary); }
.side-subtab--active { color: var(--accent-text); font-weight: 700; }
.side-subtab--active::before { background: var(--accent); }
.sidebar-spacer { flex-grow: 1; }
.side-tab--settings {
  border-top: 1px solid var(--border);
  padding-top: 16px;
  margin-top: 8px;
}

.content {
  flex-grow: 1;
  min-width: 0;
  overflow-y: auto;
  padding: 20px;
}

/* Logout confirm — same overlay/dialog shape every other confirmation in
   the app uses (Close Game-Day, Leave Table, ...); this is the first one
   AppShell itself needs, so it's defined here rather than shared, matching
   how every other confirmation dialog in the app defines its own copy. */
.overlay {
  position: fixed;
  inset: 0;
  background: rgba(20, 25, 32, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 100;
}
.dialog { width: 440px; max-width: 92vw; box-shadow: var(--shadow-md); padding: 24px; }
.eyebrow {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--text-tertiary);
}
.muted { color: var(--text-secondary); font-size: 13px; line-height: 1.6; margin: 8px 0 0; }
.actions { display: flex; gap: 14px; margin-top: 20px; }
.actions .btn { flex: 1; }
</style>
