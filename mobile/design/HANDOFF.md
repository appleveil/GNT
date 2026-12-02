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

| Design file | App screen | Notes |
|---|---|---|
| `Main.dc.html` | `DealsHomeScreen` | Search sticks at the top while the list scrolls. Balance colour: credit green with `+`, debt red with `−`, zero grey. "Profit split active" tag under the name. |
| `History.dc.html` | `HistoryScreen` | Filter chips: All / Fixed / Transfer / Profit split. Voided rows at 60% opacity with the amount struck through. Only profit split rows are tappable. |
| `Picker.dc.html` | `DealTypePickerScreen` | Shown for a player in debt. Fixed is enabled only when the balance < 0, Transfer only when > 0. Disabled cards are 45% opacity with replacement text ("No outstanding balance to forgive." / "No available balance to transfer."). |
| `Fixed.dc.html` | `FixedScreen` | "Clear all" fills in the outstanding amount. Shows an error if the amount is over the balance. The button stays disabled until the amount and reason are valid. |
| `Transfer.dc.html` | `TransferScreen` | Three parts: fixed top (available balance + search), scrolling list of players in the middle, fixed bottom (amount, reason, button). |
| `ProfitSplit.dc.html` | `ProfitSplitScreen` | Drawn at full length to show every field. The real screen scrolls, with the Save button pinned at the bottom. |
| `ProfitSplitDetail.dc.html` | `ProfitSplitDetailScreen` | Read-only. Back goes to History, not Deals. |

## States that are mockup-only (don't copy these)

- Every player row in `Main` opens Kunle's picker. In the app it opens the tapped player.
- `ProfitSplit` opens with stake, daily renewal and payout split turned on so every field is visible.
  A new arrangement in the app starts with all of them off ("No stake" / "No payout split").
- All names and amounts are sample data.

## Known issue to fix while building

`textTertiary` (#8B95A1) on `bg` (#F4F6F8) fails the 4.5:1 contrast guideline for small text
(subtitles, placeholders, section labels). Don't change it on your own; flag it to the owner.
