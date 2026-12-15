# CodeQL upload switch

Zone: yellow (`codeql/action.yml` and its payload). The pull request that adds the input deletes this note.

A private repository without GitHub Code Security rejects the SARIF upload. The `codeql` composite always uploads, product conformance requires the `codeql` job, and `require-jobs` fails a failed or skipped job. So `security-summary` cannot pass in such a repository.

## Change

- Add `upload` to `codeql`, the same name and values as `checkov-cloudformation` and `semgrep`. The default is `"true"`, so every current caller is unchanged.
- `"false"` skips both upload steps. A new step reads the filtered SARIF, prints each remaining result as rule, file, and line, writes the same table to the step summary, and fails when one remains. CodeQL stays a gate without the security tab.
- Any other value fails before analysis.
- The `security.yml` template already has a `# template:set` block in the `codeql` step's `with:`, so a product passes `upload: "false"` there. No template change.

## Tests first

- `tests/test_codeql_report.py` for the report script: no results passes, results fail and are listed, suppressed results are already gone, a missing directory fails.
- `tests/test_code_scanning_upload.py` checks that the upload steps run only when `upload` is `"true"` and the report runs only when it is `"false"`.
