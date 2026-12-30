# BACKLOG

[H001] [P0] [T1] [EXPLOIT] [TODO] [ROI: 10] | Make all unit tests pass by aligning quota registry tests with expanded pools | tests_passed 93->95 | run unittest discover
[H002] [P1] [T1] [INFRA] [TODO] [ROI: 8] | Add deterministic sensors for test count and git status | sensor_hash changes only on delta | run SENSORS.py
[H003] [P1] [T1] [EXPLOIT] [TODO] [ROI: 7] | Keep local myst and myst2 containers healthy | 2/2 node UI HTTP 200 | curl health
[H004] [P2] [T2] [EXPLORE] [TODO] [ROI: 6] | Add Phala CVM migration coverage for new pools | migrate to valid host | unittest
[H005] [P2] [T1] [EXPLOIT] [TODO] [ROI: 5] | Verify placement channels still all_ok | 10/10 channels | verify_placements.mjs
[H006] [P3] [T1] [HYGIENE] [TODO] [ROI: 4] | Compact memory and update digest | MEMORY <=200 lines | review
[H007] [P2] [T2] [EXPLORE] [TODO] [ROI: 6] | Test Akash driver with mocked console API | driver unit pass | unittest
[H008] [P2] [T1] [EXPLOIT] [TODO] [ROI: 5] | Add SQLite sync test for 12 pools | rows=12 | unittest
