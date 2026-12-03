# Deals mobile: design handoff

Canvas (source of truth for layout): https://claude.ai/artifact/LDgYpQh9mJfja89QXqZ7dG

The files in this folder are the screens from that canvas, saved as HTML. Each screen is
390 × 844 (iPhone 14/15 points). Build the React Native screens to match them: spacing,
sizes, radii, font weights, colours and copy. Read the inline `style="…"` values as the spec.
The `<script>` block at the bottom of each file holds the sample data and the screen logic.

## Rules

- **Colours:** use `src/theme/tokens.ts` only. The HTML uses the web's `oklch()` values;
  `tokens.ts` already maps them to hex (accent → `colors.accent`, `#8B95A1` → `colors.textTertiary`,
  and so on). Never hard-code a colour.
- **Fonts:** IBM Plex Sans for text, IBM Plex Mono for every money figure.
- **Native controls stay native:** date picker, keyboard, scrolling, safe areas.
  The 44 px blank band at the top of each screen stands in for the safe area. It is not a status bar to draw.
- **Don't drop behaviour the app already has.** The app has moved on since the mockup (for example,
  End arrangement now asks for confirmation and a reason, and there's a payout lifespan). If the design
  and the current app disagree on *behaviour*, keep the app's behaviour and match the design's *look*.

## Screen map

The app was restructured (Home / Payouts / Players / Ledgers / Deals tabs, live API). Deals now
lives in the **Deals tab** (`src/navigation/DealsStack.tsx`). Match these files to these screens:

| Design file | App screen | What to match |
|---|---|---|
| `Main.dc.html` | `src/screens/DealsScreen.tsx` | Each player is its **own white card** (border, radius 10, small shadow, 8 px apart), not rows inside one card. Each card has a 38 px round avatar with initials (accentBg / accentText), name, "Profit split active" line under the name, balance in IBM Plex Mono (credit green with `+`, debt red with `−`, zero grey `₦0`), chevron on the right. Search box sticks at the top while the list scrolls. |
| `Picker.dc.html` | `src/screens/DealPickerScreen.tsx` | Title = player name, subtitle "Choose a deal type". Big centred balance card (label "BALANCE", 30 px mono figure, coloured by sign). Three deal-type cards with a 36 px icon tile. Fixed is enabled only when balance < 0, Transfer only when > 0; disabled cards at 45% opacity with replacement text ("No outstanding balance to forgive." / "No available balance to transfer."). |
| `Fixed.dc.html` | `src/screens/DealFixedScreen.tsx` | Centred "OUTSTANDING" card, ₦-prefixed mono amount field (48 px tall), "Clear all (₦…)" link, over-balance error, Reason textarea, amber "can't be reversed" banner, full-width 52 px button pinned at the bottom, disabled until valid. |
| `Transfer.dc.html` | `src/screens/DealTransferScreen.tsx` | Three zones: fixed top (green "Available to transfer" banner + search), scrolling list of target players (selected = accent border + accentBg), fixed bottom (amount, reason, button). |
| `ProfitSplit.dc.html` | `src/screens/DealProfitSplitScreen.tsx` | Active-arrangement status card with progress bar at the top. Then two section cards, Stake and Payout, each with an icon tile and radio-card options; Renews as a 4-way segmented control; optional limits indented with a left rule. Save button pinned at the bottom. |
| `History.dc.html`, `ProfitSplitDetail.dc.html` | Deal history (now per player, in `DealPickerScreen`) | Use the history row style: 32 px coloured icon tile per deal type, title, reason, time, mono amount on the right; voided rows at 60% opacity with the amount struck through. Profit split records open a read-only detail view styled like `ProfitSplitDetail.dc.html`. |

Keep the app's current data, API calls and navigation. Change the **look** to match.

## States that are mockup-only (don't copy these)

- Every player row in `Main` opens Kunle's picker. In the app it opens the tapped player.
- `ProfitSplit` opens with stake, daily renewal and payout split turned on so every field is visible.
  A new arrangement in the app starts with all of them off ("No stake" / "No payout split").
- All names and amounts are sample data.

## Known issue to fix while building

`textTertiary` (#8B95A1) on `bg` (#F4F6F8) fails the 4.5:1 contrast guideline for small text
(subtitles, placeholders, section labels). Don't change it on your own; flag it to the owner.
