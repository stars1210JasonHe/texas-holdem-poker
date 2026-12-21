# Front-end redesign: what must hold, written before the redesign

Owner's choices, 2026-12-20: (1) the table becomes an oval table with seats around it, and what is broken now gets
fixed; (2) dark modern style (keep the dark base, cleaner, few emoji, one set of buttons and icons); (3) desktop
and phone both; (4) the music player collapses to one small icon in the top bar.

The options as asked were "1. change to an oval table" and "2. keep the grid, only fix what is broken"; the answer
"1 2" was read as both and confirmed the same night. The fixes and the oval table are separate commits, so either
can ship alone.

## Machine checks: `tests/test_browser_layout.py`

Headless Chromium, audio muted. Sizes: desktop 1440x900, laptop 1366x768 and phone 390x844 get every check;
landscape phone 844x390 gets L1, L2, L6, L7, L9 (a 390 px high screen need not show the whole table unscrolled).
Pages: start, lobby, create-room dialog, table waiting, table at my turn, table after the flop. Seat counts: the
main walk uses 6 seats; `test_seat_counts` walks 2, 4 and 9 seats at the three full sizes up to the flop. The walk
uses the widest name the server allows (20 characters) and a table title holding HTML. Definitions of every check
are in the test's docstring; in short:

| check | what it wants |
|---|---|
| L1 | no control covered: centre and four inner corners of every visible control hit the control itself |
| L1n | the same with a notice on screen |
| L2 | no sideways scrolling |
| L3 | at my turn: my cards, the board, the pot and the action buttons inside the view, my cards and the pot on top |
| L3b | bet panel open: its own controls inside the view and not covered |
| L4 | seats around the board, no seat on another seat or on the board (also after the flop: L4f) |
| L4s | after the flop, the five board places (dealt cards and empty slots) have one size |
| L4n | the turn notice sits on no seat, the board, the pot or my cards |
| L5 | not a machine check: the look of undealt slots, judged by eye (number kept so the names match the plan) |
| L6 | the collapsed music player covers at most 60x60 px |
| L7 | no page error from the start page to the end of one whole hand |
| L8 | an HTML table title is shown as text in the lobby and on the table page, never run |
| L9 | top bar: items 4 px apart and inside the bar, no button label on two lines |

Static controls that prove the checks can fail: `test_l1_corner_probe_can_fail` (a block over a button's edge,
plus a round button that must read clean), `test_l3_cover_check_can_fail` (a bar over the cards),
`test_l9_nav_check_can_fail` (a name running into the title, a wrapping exit label).

## Negative control: main before the redesign (1df4605), test at 60dd140, 2026-12-21

13 failed, 3 passed (the 3 static controls), 351 s. Every walk fails. Findings by page and check, counted over the
4 layout walks and 9 seat-count walks:

| page | findings |
|---|---|
| start | L6 x4, L1 x1 (phone: the music panel covers every control) |
| lobby, create, table | L6 x4 each, L1 (lobby x4, create x2, table x4), L9 x1 each (phone) |
| my turn | L1 x13, L1n x4, L3 x12, L3b x1, L4 x12, L6 x13, L9 x4 |
| after the flop | L1 x12, L3 x12, L4 x12, L6 x12, L9 x4 |

Readings behind them:
- L6 music panel 25467 px^2 on desktop, laptop and landscape; 271440 px^2 on the phone (the whole screen).
- L3 at my turn: cards 901-997 and buttons 1045-1085 px down, on a 900 px desktop and on a 768 px laptop; on the
  phone, cards at 1515-1611 and buttons at 1659-1699 of 844.
- L9 on the phone: the title spills out of the bar, the name touches it, the exit label breaks onto 4 lines.
- L1n: the music panel's parts (volume control, settings) sit on "add bot" and "leave table".
- L4s and L4n read clean on main. L4s: its board draws dealt and undealt cards with the same function and size.
  L4n: main's seats carry no `data-seat`, so on main the check sees only the board, the pot and my cards, not the
  seats. These two checks guard the new layout against its own failure modes, seen in its screenshots on
  2026-12-21; their discriminating runs are the positive controls below, not this one.

## Positive controls on the redesign before its last fixes

- 15051b2 (table page, first version), phone: L3 "my card 0 covered at (0.5,0.5) by #callBtn" (the action bar
  over my cards), found by eye first.
- f8b1630 (merged branch before the notice and card-size fix): phone L4n "notice overlaps seat 3", flop L4 "seat 2
  overlaps the board", L4s "64x96 64x96 64x96 40x56 40x56"; desktop L4n and L4s "64x96 ... 62x87".
- wip-frontend before f6d8590: phone L9 "title and name -2 px apart", "exit label on 2 lines".

## After the redesign

Filled in from the final run in a second clone; screenshots before and after go to the owner, and nothing merges
to main before the owner has seen them and said OK.

## Also must hold

- Every existing test still passes, browser tests included (`tests/test_browser_*.py`), and the full suite has no
  new failure. Element ids the tests and the page script use (`#foldBtn`, `#myCards`, `#communityCards`, ...) keep
  their ids; seats may add `data-seat`.
- Nothing about the game changes: only templates, CSS and page script that draws them.
- Every innerHTML on the table page and in the lobby passes user text through the escaping helper (read through
  on f8b1630: none found unescaped).

## Judged by eye (screenshots, every size, before and after), not by the test

- Board slots for cards not yet dealt read as empty slots, not as face-down cards.
- Dealer / blind markers, whose turn it is, folded players, bets in front of seats: readable at a glance.
- The bot "thinking" pill does not cover anything.
- One look across start, lobby and table: same colours, buttons and type.
