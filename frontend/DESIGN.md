# Freelance Simulator: visual direction

## Idea: the duplicate order book

Freelance work is paperwork: a brief, a bid, a contract, a deadline, an invoice. The interface borrows from the carbon-copy order book, the triplicate form whose top sheet is white, whose copy is carbon blue, and whose last page is pink. Two marks carry the whole system:

- **Carbon blue ink** is the user's real work: actions, links, agreed terms, focus.
- **The pink copy** is the simulation. Anything invented by the platform (clients, competitors, bids, "viewing now", "client online") carries a **dashed magenta mark**. Dashed means "not a real person", always and only. The footer explains the mark on every page, so the product says plainly that clients and competitors are simulated (spec §10).

Deadlines are real time. So the most characteristic thing in this world is a work order with a deadline that is actually ticking, and the login hero shows one.

## Palette

Tokens live in `assets/css/tokens.css` and use `light-dark()`, so `prefers-color-scheme` drives the theme by default. `<html data-theme="light|dark">` forces one or the other (no toggle UI yet).

| Token        | Light ("day shift") | Dark ("night shift") | Role |
|--------------|---------------------|----------------------|------|
| `--paper`    | `#EEF1F8`           | `#0C1130`            | Page background: cool form paper, never cream |
| `--sheet`    | `#FFFFFF`           | `#141B42`            | Rows, slips, panels |
| `--ink`      | `#19214D`           | `#E8EBFB`            | Text: navy ballpoint, a real hue rather than a near-black |
| `--ink-soft` | `#596189`           | `#9BA3C9`            | Secondary text, labels (≥ 5:1 on paper) |
| `--rule`     | `#CED4E6`           | `#283166`            | Hairlines, ledger separators |
| `--carbon`   | `#2B3DDB`           | `#8E9CFF`            | Primary action, links, focus ring, agreed terms |
| `--sim`      | `#C4166E`           | `#FF6FB0`            | Simulated layer only: dashed marks, the "simulated" tag |
| `--easy`     | `#1E9E5A`           | `#44CF85`            | Difficulty stripe: easy |
| `--medium`   | `#EDB200`           | `#F5C842`            | Difficulty stripe: medium |
| `--hard`     | `#D63A2F`           | `#FF6B5E`            | Difficulty stripe: hard (reserved), and errors |
| `--live`     | `#0E9FB3`           | `#3DD5E8`            | Presence dots ("client online") |

Rules:
- `--sim` is never decoration and never an action color. If something is magenta, it is simulated.
- Difficulty color is never the only signal. Every stripe sits next to a text chip ("Easy", "Medium"). Yellow on white is below 3:1, so the chip carries the meaning.
- Errors use `--hard` text on `--sheet`, with the message written as direction ("Try again" plus what to check).

## Typography

- **Display and figures: Fira Sans Extra Condensed** (500/600/700). Docket and ticket lettering: page titles, order titles, and above all numbers (budget, countdown, bids) set large with `tabular-nums`, so a ticking deadline doesn't jitter.
- **Body and UI: Golos Text** (400 to 700, variable). A Cyrillic-first grotesk, clear at 14 px in dense rows.
- Both ship Cyrillic and Latin Extended for `ru en es pt`. They load from Google Fonts with `display=swap`, and the fallbacks are `Arial Narrow`/`system-ui`.

Scale (rem at 16 px, Bringhurst's classic ladder): 12, 14, 16, 18, 21, 24, 36, 48, 60, 72. Body 16/1.5. Dense rows 14/1.4. Display 0.95 to 1.05 leading with slightly negative tracking.

Avoid: all-caps labels, eyebrow labels above headings, middle-dot meta strings, a monospace face for data labels, `→` in buttons, one accented word inside a headline.

## Layout

- Content column max 72rem with a 16 px side gutter on phones, 32 px from 48rem up. Text is left-aligned throughout, and measures stay under 70ch.
- Header: wordmark (with "Simulator" set inside the dashed sim frame), then the session and locale switcher on the right. Footer: the simulation notice and the dashed-mark legend.
- Radii by role, not one radius everywhere: sheets and slips `2px` (paper), controls `6px`, chips `4px`. Paper sits on paper, separated by 1 px `--rule` hairlines. No drop shadows: the hero slip gets its depth from the carbon copy sheet lying under it.

### Feed: the approved hybrid layout (spec §6.2, built in Task 15)

List view (default): a dense ledger of rows separated by 1 px hairlines.

```
┌─┬──────────────────────────────────────────┬────────────┬───────────────────────┐
│▌│ Landing page for a bakery         [Easy] │ $120       │ ◉ client online       │
│▌│ One page with menu, hours and a map…     │ 3 days     │ 👁 4 viewing now      │
│▌│ [HTML] [CSS] [JavaScript]                │ 7 resp.    │ ⧗ waits until 18:00   │
│ │                                          │ low $45    │                       │
└─┴──────────────────────────────────────────┴────────────┴───────────────────────┘
 stripe        main (title, 1-line brief, chips)  money/terms   competition signals
```

| Token               | Value                                            |
|---------------------|--------------------------------------------------|
| `--stripe-width`    | `6px`, full row height, color by difficulty      |
| `--row-min-height`  | `76px`                                           |
| `--feed-columns`    | `var(--stripe-width) minmax(0,1fr) 9.5rem 15rem` |
| `--card-min`        | `18rem` (cards view grid `auto-fill`)            |
| chip                | Golos 12.5 px/500, `--carbon` text on `--carbon-wash`, radius 4 px |
| sim value           | ink text with a 1.5 px dashed `--sim` underline (`.sim-value`) |
| presence dot        | 8 px `--live` circle                             |

- Title: Fira Sans Extra Condensed 21 px/600, one line with an ellipsis. Brief: Golos 14 px `--ink-soft`, one line.
- Competition signals (responses, lowest bid, viewing now, client online, "client waits until…") are simulated, so every one of them uses `.sim-value` and the column carries one `SimTag` in its header.
- Freshness is relative time in `--ink-soft`.
- Cards view (secondary): the same content in an `auto-fill, minmax(var(--card-min), 1fr)` grid, with the stripe moved to the card's top edge (6 px tall). The List/Cards toggle is a two-segment control and the choice persists in `localStorage`.
- Below 48rem, rows collapse to two lines: title and chips, then money and signals in one wrapping line.

### Order room (Task 16)

`/{locale}/orders/{id}` is the order's working sheet:

- **Header.** "All orders" back link, the order title (display face, up to 60 px), "Client: <name>" with the name as a `.sim-value` plus one `SimTag`, then the progress line.
- **Progress line.** Six steps (Applied, Negotiating, Terms agreed, In progress, Delivered, Reviewed), each a 3 px top rule: carbon for steps reached, `--rule` for steps ahead, the current one in carbon with `aria-current="step"`. A failed or expired order stops at the last step it reached and ends in a `--hard` outcome step. Below 40rem the other steps shrink to bare rules and only the current label shows.
- **Two columns from 64rem.** The brief and the chat on the left; a 23rem side column with the result, the countdown, the contract, the delivery form and the delivery summary. On phones the side column comes first, since it holds what needs doing now.
- **Chat.** Client bubbles carry the dashed magenta border (simulated); the user's own bubbles are carbon wash with a solid carbon edge (real work); platform notices sit centered in `--ink-soft`. "<name> is typing…" shows in a dashed bubble while the client owes a reply to the user's last message. It does not animate (no idle motion).
- **Contract.** Agreed terms are carbon figures with a carbon edge on the card. Confirm is the one primary action and is disabled until the client has agreed to price, deadline and scope.
- **Countdown.** Carbon top rule while time is left, `--hard` once overdue ("Late by"). Figures are tabular, so the ticking clock never jitters.
- **Result.** Score out of 100 and three bars (checklist /50, communication /30, deadline /20). The client's review sits in the dashed sim box, since the client is simulated.

### Portfolio (Task 17)

- **Case sheet** (`portfolio/CaseCard`). A filed case: a 3 px carbon top rule (graded real work), the "Simulated project" tag in the dashed sim frame, the title (display face, 24 to 36 px), the brief summary, then the facts line (agreed price, delivered site, review date) under a hairline. From 48rem the grade sits in a 15rem right-hand column behind a hairline: the total out of 100 in carbon figures, then checklist /50, communication /30 and deadline /20 with 4 px bars. The client's review sits in the dashed sim box, since the client is simulated.
- **Delivered site.** Linked only when it parses as http(s) (`rel="noopener noreferrer nofollow"`, new tab); anything else is shown as plain text.
- **Visibility switch** (owner view only). A paper switch: a 46 x 28 px control with the 6 px control radius, carbon when on. It shows the requested state at once, stays disabled while saving and falls back on failure, with the error under it.
- **Owner page** `/{locale}/portfolio`: title, then the "Public page" panel (a carbon left edge once the page is open, with the address, Copy link and "Published: n of m"), then the case sheets. Empty state: an empty case folder with a call to the feed.
- **Public page** `/{locale}/p/{slug}`: a 48 to 72 px title, then the simulator notice in the dashed sim box at 18 px (the one statement every visitor reads before the cases), then the case sheets without owner controls, and a quiet invite to try the simulator. Rendered on the server; not-found answers 404 with `noindex`.

## Motion

- **One orchestrated moment:** on the login page the sample order slip prints out of a dispatch slot (720 ms, `--ease-out`). When it lands, the deadline starts ticking. Nothing else moves on its own.
- Motion that answers an action is welcome: the locale switcher's ink bar slides to the chosen language (200 ms), buttons press 1 px down, and the List/Cards toggle cross-fades its view (Task 15).
- No scroll-triggered fade-ups, no hover lift on every card, no idle pulsing dots.
- `prefers-reduced-motion: reduce` removes the print and the slides. Content appears in place, and the countdown still ticks because it is information, not motion.

## Components in place

- `BrandMark`: the wordmark, translated per locale, with the framed word in the dashed sim frame.
- `SimTag`: the "simulated" tag (dashed magenta, sentence case). Use it once per simulated group, and `.sim-value` for each value inside the group.
- `LocaleSwitcher`: `ru en es pt` as a segmented control, with each language's endonym as its accessible name.
- `OrderSlip`: the login hero.
- `feed/FeedRow`: one order in the feed, `variant="row"` for the ledger or `"card"` for the grid. The difficulty stripe falls back to a neutral `--rule` color for an unknown difficulty. Its competition group is a `role="group"` labelled as simulated.
- `feed/FeedFilters`: stack chips, a budget range in whole currency units, a deadline select and a difficulty segmented control. Filters live in the page URL (`stacks`, `budget_from`, `budget_to`, `deadline`, `difficulty`).
- `feed/EmptyFeed`: the empty states (no profile, filters too narrow, nothing left for the profile). Each one has a call to action.
- `feed/OrderDetail`: the order panel, a native modal `<dialog>` that slides in from the right and becomes a full-screen sheet on phones. The simulated market sits in the same dashed box as on the login slip.
- `order/ChatPanel`: the order chat. Polls every 5 s (one request at a time, paused in a hidden tab, backing off on errors, stopped once the order is final), shows only delivered messages, renders text only.
- `order/ContractCard`: price, deadline and scope, with Confirm enabled only for an agreed order with all three terms.
- `order/Countdown`: time to `deadline_at`; overdue strictly after it.
- `order/DeliverForm`: site URL, optional GitHub repository and declared stack, with API errors placed next to their field.
- `order/ResultPanel`: under review, the score and the client's review, or why the order failed or expired. A reviewed order links to the portfolio.
- `SimTag` takes an optional `label` and `hint` for a more precise name ("Simulated project").
- `portfolio/CaseCard`: one case, in the public view or, with `owner`, with the visibility switch and the link to its order.

## Copy

Plain verbs, sentence case, from the user's side: "Sign in with Google", "Try again", "Back to sign-in". Errors say what happened and what to do next, and never apologize. Every visible string comes from `i18n/locales/*.json`. `npm run check:locales` keeps the four files key-identical.
