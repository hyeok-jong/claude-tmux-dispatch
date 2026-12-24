# Files between workers

No shared repository is needed. In this order:

1. **If the machines reach each other, move it directly.** Worker A commits and pushes in its project; tell worker B to pull (default, it leaves a record). Files that do not belong in git (large outputs, figures): A runs `scp path B:path` itself.
2. **If they do not, the worker stops trying.** It hands the dispatch the file list, the source path (A) and the target path (B), and stops, instead of spending time hunting for a way around.
3. **The dispatch carries it through its own machine:** `scp A:path dispatch/transfer/<date>_<what>/` then `scp dispatch/transfer/<date>_<what>/… B:path` (`docker cp` for containers), then tells the receiving worker where it put it. **The copy in between lives only in `dispatch/transfer/<date>_<what>/`**, never in the home folder, a temp folder or another project, so it can be found again when the disk fills up. It never goes into git (it may be a large model or private data): if `dispatch/transfer/` is not in `.gitignore`, add it before moving anything.
4. **Personal or confidential data never moves before the user says so** (at any step).

Short things (an answer, a number, a snippet) go from A's summary into B's next message.
