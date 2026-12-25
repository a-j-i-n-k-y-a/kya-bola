# Start here

1. Open Terminal in this folder and run `claude`
2. Paste this as the first message:

> Read CLAUDE.md and everything in docs/. Then tell me, in simple numbered steps, how one errand moves through the system, and list anything unclear or contradictory in the plan. Do not write code yet.

3. When its answer looks right, paste:

> Build milestone 2 from docs/BUILD_PLAN.md: the backend tables, move_errand(), the price rule and the tool endpoints, with tests. Keep LIVE_CALLS false. Show me the tests passing, then explain the flow.

4. Then continue one milestone at a time: "Build milestone 3", and so on.

Put your keys in a file called `.env` (copy `.env.example`). Never paste keys into chat or commit them.
