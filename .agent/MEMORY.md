# MEMORY

## Facts
- [EV: python3 -m unittest discover -s tests -> exit=1, 93 passed, 2 failed] Baseline tests.
- [EV: git status --short --branch -> agent/autoloop] Working branch created.
- [EV: curl 127.0.0.1:4449 -> HTTP 200] Primary MYST node UI is up.
- [EV: curl 127.0.0.1:4450 -> HTTP 200] Local replica myst2 is up.

## Patterns
- Quota registry expanded to 12 compute pools; tests still expect 9 pools.

## Dead Ends
- Web search is unavailable in this environment.

## Facts
- [EV: python3 .agent/verify.py -> exit=0, metric=95/95] All unit tests pass after opt-in GPU pools.

## Dead Ends
- Internet access is unavailable in this environment (web search, DNS, Akash RPC all fail).
- New free compute quotas cannot be discovered or deployed until connectivity returns.

## Infra readiness
- Installed phala CLI (v1.3.1) and nosana-node (v1.1.122) for future crypto-native deploys.
- Akash CLI (2.4.1) ready with key temir.
- Added extra capsule to IPFS: QmR11ELPzvkakZjUnZLJLr4kHyx3myAZCZKrnweFF2YhUb (pinned).
