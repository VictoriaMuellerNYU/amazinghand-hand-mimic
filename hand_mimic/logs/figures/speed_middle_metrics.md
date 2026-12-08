Source: `hand_mimic/logs/speed_test_middle_20261208_105651.csv` (metrics via `motion_log.metrics`, theta1; n = trials per cell; mean ± SD)

| Speed | n | Close 10→90 % (ms) | Open 10→90 % (ms) | Peak speed close / open (°/s) | Final error, worst servo (°) | Dead time (ms) | Other fingers moved, max (°) |
|---|---|---|---|---|---|---|---|
| 1 | 3 | 1750 ± 1 | 1730 ± 5 | 107 ± 10 / 130 ± 6 | 1.1 ± 0.5 (max 1.5) | 115 ± 3 | 0.3 |
| 3 | 3 | 586 ± 0 | 573 ± 2 | 231 ± 11 / 225 ± 0 | 0.9 ± 0.6 (max 1.5) | 65 ± 11 | 0.3 |
| 5 | 3 | 347 ± 0 | 343 ± 1 | 355 ± 6 / 358 ± 6 | 0.8 ± 0.5 (max 1.2) | 55 ± 5 | 0.3 |
| 7 | 3 | 251 ± 1 | 245 ± 3 | 505 ± 6 / 492 ± 6 | 0.9 ± 0.6 (max 1.5) | 49 ± 4 | 0.3 |

- close: move time decreases with speed: **yes** (1750 > 586 > 347 > 251 ms)
- close: largest SD 1 ms vs smallest gap between speeds 96 ms
- open: move time decreases with speed: **yes** (1730 > 573 > 343 > 245 ms)
- open: largest SD 5 ms vs smallest gap between speeds 98 ms
- final error ≤ 5° at every speed: **yes** (worst 1.5°)
- other fingers moved < 2°: **yes** (max 0.3°)

Figure: `hand_mimic/logs/figures/speed_middle.png`
