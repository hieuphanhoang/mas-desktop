# Model runs that could reach a vendor

Budget for this folder: 6 claude, 6 codex. Runs stopped by the deny proxy or sent to the local stub never reach a vendor;
they are listed in RESULTS.md, not here.

| # | CLI | Purpose | Model | Effort | Result |
|---|---|---|---|---|---|
| 1 | claude | subscription, no key, nothing chosen, network on | haiku | low | exit 0, error=False: 'OK' |
| 2 | claude | fake ANTHROPIC_API_KEY while the subscription login is present | haiku | low | exit 1, error=True: 'Invalid API key · Fix external API key' |
| 3 | claude | fake CLAUDE_CODE_OAUTH_TOKEN while the subscription login is present | haiku | low | exit 1, error=True: 'Failed to authenticate. API Error: 401 OAuth access token is invalid.' |
| 4 | claude | marker chosen: is its tool really callable | haiku | low | exit 0, error=False: 'pong' |
| 5 | codex | subscription, isolated flags, nothing chosen: model lists its mcp__ tools | gpt-6-luna | low | exit 0: "['NONE']" |
| 6 | codex | isolated flags, marker chosen: is its tool really callable | gpt-6-luna | low | exit 0: "['pong']" |
| 7 | codex | fake CODEX_API_KEY while the ChatGPT login is present | gpt-6-luna | low | exit 1: 'unexpected status 401 Unauthorized: Incorrect API key provided: <redacted>. You ' |
