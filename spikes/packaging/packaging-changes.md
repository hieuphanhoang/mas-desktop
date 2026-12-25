# Packaging test: changes between runs

Latest run: 17 of 17 checks pass in all four combinations (full and slim bundle, plain and non-ASCII folders).

- First run: 3 checks failed, all because of the test itself. The stand-in lead agent never wrote its own reply, the Owner reply was sent to a thread type that does not accept it, and the leftover check counted the test's own proxy. Fixed in the test; the engine was not changed.
- One later run missed a very short process while sampling. That check now needs every write it saw to use the bundled Python, plus a direct look at which Python `uv` picks.
- Added: a control request that the proxy must refuse and log; state, profile and project in non-ASCII folders.
