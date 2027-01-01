# portableops
Portable AGENTS instructions for work outside of ABUZUCOM organization repos

## Files

* `AGENTS.md` holds the full policy. Use it where a tool reads a complete instruction file.
* `PORTABLE-5000.md` holds a condensed policy. Use it where a tool caps instruction length.
* `PORTABLE-2000.md` holds a minimal policy. Use it where a tool caps instructions at 2,000 characters.

## Size limits

`PORTABLE-5000.md` stays at or under 5,000 bytes. Some instruction fields cap input at 5,000 characters. `PORTABLE-2000.md` stays at or under 2,000 bytes for fields capped at 2,000 characters. `AGENTS.md` stays at or under 32,768 bytes. All policy files use 7-bit ASCII. One byte equals one character in that encoding.

## Checks

The `policy-checks` workflow runs on pull requests and on pushes to `main`. It fails when a policy file exceeds its size limit. It also fails when any policy file contains non-ASCII characters.

The `policy-size-report` workflow comments on each pull request that touches a policy file. The comment lists each file size, limit, and headroom. Later runs update that one comment.

Run the checks locally:

```bash
python3 -m unittest discover -s tests
python3 scripts/check_policy_size.py --root .
```

## Roadmap

The roadmap lives in GitHub issues. The [task index](https://github.com/abuzucom/portableops/issues/4) shows
which tasks can start now.
