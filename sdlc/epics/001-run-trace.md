# Run trace: status

Design: [`docs/run-trace.md`](../../docs/run-trace.md) · Base branch: `main` · State: in progress

| Piece | Feature | Issue | Pull request | Status |
| :-- | :-- | :-- | :-- | :-- |
| 1: The run's notes | | | | planned |
| 2: The page of the run | | | | planned |
| 3: The skills know the trace (in `ly2xxx/sdlc-github`) | | | | planned |

Status is one of: `planned`, `building` (the run has started), `in review` (the
pipeline's pull request is open), `merged`.

## Next

The design's pull request waits for its review. Before piece 1, the owner adds the `OLLAMA_API_KEY` secret to this
repository, and the `sdlc` label is made.

## Deviations and follow-ups

- The review of a big change doesn't see all of it: the diff is cut at 60,000 letters and its files are in
  alphabetical order. In both pieces of the shows' run trace (`ly2xxx/.vdlc-shows`, pull requests 77 and 83) program
  files had no room, in 83 all of them. The trace makes this visible; it doesn't change it.
