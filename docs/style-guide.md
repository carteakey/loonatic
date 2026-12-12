# Loonatic Style Guide — Mint Press

Loonatic uses **Mint Press Brutalism**: Canadian banknote craft and the polygonal loonie coin fused with Bloomberg-terminal density. Hard 1px rules, double-hairline ledger dividers, 45° milled-coin chamfers, zero blur, and a disciplined palette of **Boreal Teal**, **Loonie Brass**, and **Loon-Eye Crimson** on **Night Lake** obsidian or **Cotton Paper**.

## Logo & Icon

Primary brand assets:

- `assets/loonatic-logo.png` — horizontal lockup on Cotton Paper (`#F5F2E9`): right-facing geometric loon in pine charcoal inside a burnished brass polygonal loonie ring notched with three rising boreal-teal bars, paired with the two-tone `Loon` + `atic` wordmark and brass mint rule.
- `assets/loonatic-icon.svg` — pure-vector mark (transparent background).
- `assets/loonatic-icon.png` — 512×512 square app icon on Cotton Paper.
- `frontend/public/favicon.svg` — adaptive SVG favicon (`prefers-color-scheme: dark` flips to Loonie Brass `#D4A43A`, Boreal Teal `#1D9E75`, and Banknote Ivory `#F3EFE6`).
- `frontend/public/favicon.ico` (16/32/48px) and `frontend/public/apple-touch-icon.png` (180×180 on Night Lake `#0B0F0E`).
- `frontend/src/components/layout/LoonaticMark.jsx` — inline SVG mark driven by `var(--brass)`, `var(--accent)`, and `currentColor`.

Keep clear space around the lockup equal to at least the height of the capital `L`. Do not add blur shadows, gradients, glows, or rounded badges.

## Palette

### Brand Swatches

| Swatch | Hex | Role |
| --- | --- | --- |
| **Boreal Teal 500** | `#1D9E75` | Primary action, active nav/tab, positive signal (Night Lake) |
| **Pine Teal 700** | `#0F6E56` | Primary action, wordmark tail, positive signal (Cotton Paper) |
| **Loonie Brass 500** | `#D4A43A` | Signature secondary accent: coin ring, stamps, pending/stale warns, `⌘K` accents, Net Worth line (Night Lake) |
| **Burnished Brass 700** | `#9C6F10` / `#B8861B` | Signature secondary accent on Cotton Paper & print lockup |
| **Night Lake** | `#0B0F0E` | Dark theme primary surface |
| **Cotton Paper** | `#F5F2E9` | Light theme primary archival banknote surface |
| **Banknote Ivory** | `#F3EFE6` | Dark theme primary ink |
| **Pine Charcoal** | `#111816` | Light theme primary press ink |
| **Loon-Eye Crimson** | `#E05248` / `#C63A32` | Negative values, destructive actions, and sync errors only |

### Dark Theme — Night Lake (`data-theme="dark"`)

| CSS token | Value |
| --- | --- |
| `--paper` | `#0B0F0E` |
| `--paper-2` | `#111716` |
| `--ink` | `#F3EFE6` |
| `--ink-2` | `#A3ACA7` |
| `--ink-3` | `#626E69` |
| `--rule` | `#1C2522` |
| `--rule-2` | `#2E3B36` |
| `--rule-3` | `#4A5A54` |
| `--hover` | `#151D1B` |
| `--select` | `#1B2623` |
| `--accent` / `--accent-2` | `#1D9E75` / `#157A5A` |
| `--accent-ink` | `#06110D` |
| `--accent-tint` | `rgba(29, 158, 117, 0.14)` |
| `--brass` / `--brass-2` | `#D4A43A` / `#E5BA59` |
| `--brass-ink` | `#0B0F0E` |
| `--brass-tint` | `rgba(212, 164, 58, 0.14)` |
| `--pos` / `--neg` / `--warn` | `#23B586` / `#E05248` / `#D4A43A` |

### Light Theme — Cotton Paper (`data-theme="light"`)

| CSS token | Value |
| --- | --- |
| `--paper` | `#F5F2E9` |
| `--paper-2` | `#ECE7DA` |
| `--ink` | `#111816` |
| `--ink-2` | `#4A5550` |
| `--ink-3` | `#838D88` |
| `--rule` | `#DDD7C8` |
| `--rule-2` | `#C4BCA9` |
| `--rule-3` | `#9A9280` |
| `--hover` | `#EDE8DC` |
| `--select` | `#E5DFCF` |
| `--accent` / `--accent-2` | `#0F6E56` / `#0A503E` |
| `--accent-ink` | `#F8F6F0` |
| `--accent-tint` | `rgba(15, 110, 86, 0.11)` |
| `--brass` / `--brass-2` | `#9C6F10` / `#B8861B` |
| `--brass-ink` | `#F8F6F0` |
| `--brass-tint` | `rgba(156, 111, 16, 0.12)` |
| `--pos` / `--neg` / `--warn` | `#0F6E56` / `#C63A32` / `#9C6F10` |

## Signature Mint Press Motifs

- **Two-tone Mint Trim Bar:** Hard-stop `3px` bar (`62%` Loonie Brass / `38%` Boreal Teal, zero gradient fade) topping the sidebar and login vault card.
- **Double-Hairline Ledger Rules:** Primary horizontal dividers (`.app-header`, `.logo`, `.section-head`, `.login-card .tag`) pair a crisp `1px solid var(--ink)` line with a recessed `1px` rule offset by `3px`, echoing engraved ledger and banknote framing.
- **Chamfered Loonie Corners (`--chamfer-sm` / `--chamfer-oct`):** 45° diagonal `clip-path` cuts on `.btn-primary` and `.chat-toggle` echoing the polygonal loonie rim—never rounded SaaS pill buttons.
- **Mint Stamps (`.mint-stamp`):** Compact uppercase monospace stamps bordered in Loonie Brass (`[CAD · LOCAL LEDGER]`, `[CAD · SQLITE]`, `[PROVISIONAL]`).
- **Native Browser UI:** `<meta name="color-scheme" content="dark light">`, `accent-color: var(--accent)`, `scrollbar-color`, `::selection` in `--brass-tint`, `2px solid var(--brass)` `:focus-visible` outlines, and `prefers-reduced-motion` support.

## Typography

- UI prose: `Inter` (`13px` base), falling back to system sans.
- Numbers, tables, navigation, stamps, and headers: `JetBrains Mono` with `font-variant-numeric: tabular-nums`.
- Compact labels: uppercase, `9px–10px`, `0.12em–0.18em` letter spacing.
- Keep surfaces operational, never marketing-heavy.

## Layout & Interaction

- Hard `1px` rules, zero border-radius, zero blur drop-shadows (hard `4px 4px 0` offset ink press frames allowed only on floating overlays like `.palette`, `.login-card`, and `.toast`).
- Tight spacing scale: `4, 8, 12, 16, 24, 32, 48, 64px`.
- **Teal** = primary action, positive delta, active navigation.
- **Brass** = secondary emphasis, hover shift on primary CTA, pending/stale warnings, keyboard shortcuts (`kbd`), and net worth trendlines.
- **Crimson** = negative values, destructive actions, and sync/auth errors only.

## Voice & Copy

- Product name: `Loonatic`.
- Positioning: privacy-first, self-hosted AI personal finance for Canadians.
- Tone: direct, local-first, finance-literate, with dry Canadian/mint wit only in quiet chrome (e.g. `"Your Ledger · Minted Locally"`, `"Quiet lake — no transactions match."`)—never on numbers, warnings, or errors.
