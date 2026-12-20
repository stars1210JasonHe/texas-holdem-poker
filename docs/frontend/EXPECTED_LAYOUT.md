# Front-end redesign: what must hold, written before the redesign

Owner's choices, 2026-12-20: (1) the table becomes an oval table with seats around it, and what is broken now gets
fixed; (2) dark modern style (keep the dark base, cleaner, few emoji, one set of buttons and icons); (3) desktop
and phone both; (4) the music player collapses to one small icon in the top bar.

## Machine checks: `tests/test_browser_layout.py`

Desktop 1440x900 and phone 390x844, headless Chromium, pages: start, lobby, create-room dialog, 6-seat table
waiting, 6-seat table at my turn. Definitions in the test's docstring.

| check | must read after the redesign | read on 1df4605 (main before the redesign), desktop / phone |
|---|---|---|
| L1 no control covered | 0 on every page, both sizes | table 4 / at least 6 covered, my turn 3 / at least 6 (the test prints the first 6); phone start: name, password, login, register, join all covered by the music panel |
| L2 no sideways scrolling | <= 1 px | 0 / 0 (passes already) |
| L3 at my turn nothing to scroll for | 0 items outside the view | cards bottom 997 of 900, buttons 1045-1085 of 900 / cards 1475-1571 of 844, buttons to 1707 |
| L4 seats around the board | 0 findings | no seat below the board / board not between seats either way |
| L6 music player collapsed <= 60x60 px | <= 3600 px^2 | 25467 / 271440 px^2 |
| L7 no page error | 0 | 0 / 0 |

So on 1df4605 both sizes FAIL (L1, L3, L4, L6). That is the negative control: the test can fail, and fails for
the reasons a person sees in the screenshots.

## Also must hold

- Every existing test still passes, browser tests included (`tests/test_browser_*.py`), and the full suite has no
  new failure. Element ids the tests and the page script use (`#foldBtn`, `#myCards`, `#communityCards`, ...) keep
  their ids; seats may add `data-seat`.
- Nothing about the game changes: only templates, CSS and page script that draws them.

## Judged by eye (screenshots, both sizes, before and after), not by the test

- Board slots for cards not yet dealt read as empty slots, not as face-down cards.
- Dealer / blind markers, whose turn it is, folded players, bets in front of seats: readable at a glance.
- The bot "thinking" notice does not cover anything (L1 sees it only when it happens to be on screen).
- One look across start, lobby and table: same colours, buttons and type.
