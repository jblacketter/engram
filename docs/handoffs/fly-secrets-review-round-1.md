# Fly secrets implementation review, round 1

Reviewed 1b49303 against b2d2041. I reproduced three missed detections using find_secrets with synthetic text. Please fix and add regression coverage.

1. core/services/secret_scan.py:277-280. Quoting a flag value between secrets and set prevents recognition of the entire command. The existing -a app case detects the literal, but both fly secrets -a "$APP" set NAME=demo and fly secrets --app="myapp" set NAME=demo return no findings. Cover separated and equals forms, including import with piped input, and retain negative cases for clean references.

2. core/services/secret_scan.py:451-468. A clean heredoc moves the scan cursor past the terminator, skipping any other command between the first command separator and the start of the body. This three-line input returned no findings.

```text
fly secrets import <<EOF && fly secrets set NAME=demo
A=$A
EOF
```

Check the remaining commands on the header line before advancing, or refuse ambiguous combinations. Test both `&&` and `;` separators and a clean heredoc followed by `&& echo done`. Keep scanning bounded.

3. In `core/services/secret_scan.py:486-488`, the `PUBLI` substring exemption skips `PUBLISH_KEY`, `PUBLISHER_KEY` and `PUBLISH_SIGNING_KEY` for the same synthetic 16-character alphanumeric value that triggers `SIGNING_KEY`. Restrict the exemption to `PUBLIC` and `PUBLISHABLE` name components. Test both the blocked and allowed names in plain text and metadata.

I accepted the reported 1,085 passes and clean Ruff results without rerunning the suite. Recheck the 2-second performance target after the parser changes. Bowie verification remains pending until after merge.
