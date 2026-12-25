# Address and session: what changed since the previous run

- "page": fail -> pass. The first run expected a worker started by the page to get no session. Electron counts such a worker as the main frame, so this is now recorded as a finding, not a pass condition. Phase 1 blocks workers that are not app files through the content policy.
- All other parts: same result.
