# Workflow conformance

Checks the caller's workflows.

- Every `uses` is a 40-character commit SHA, or a local `./` action.
- `runs-on` is `ubuntu-26.04` or `macos-26`.
- Container and service `image` values are pinned by digest.
- Each workflow has top-level `permissions: contents: read`.
- `lint.yml`, `test.yml`, and `security.yml` exist. Their gates are `lint`, `test`, and `security-summary`.
- Each of those gates has `if: always()`, lists every other job in its file under `needs`, and pins `lx-software-ltd/actions/require-jobs` by commit SHA.
- `pull_request` on `lint.yml`, `test.yml`, and `security.yml` has no `paths` or `paths-ignore` filter.
- The repository uses one `lx-software-ltd/actions` commit, and that `uses` line has a `# main YYYY-MM-DD` comment.
- A `.pre-commit-config.yaml` block for this repository has its own `rev`, and that `rev` equals that commit.

`profile: product` also requires `security.yml` jobs `checkov`, `codeql`, `pii-denylist`, `secrets-scan`, `dependency-audit`, `bandit`, `npm-audit`, `semgrep` named `semgrep/ci`, and `security-summary`, plus `lint.yml` jobs `node-lockfiles` and `python-requirements`. A `check-lockfiles.yml` or `semgrep.yml` file is a finding. `profile: producer` is this repository.

`mode` is `enforce` or `warn`. Enforce exits 1 when there is a finding. Warn prints the findings and exits 0. The default is `enforce`.

`alignment` is `warn` or `enforce`. It applies to three product checks: no direct `actions/setup-node` or `actions/setup-python`, quoted or not; `cdk-diff` and `cdk-deploy` name the same `plan-file` or the same inline `plan` when both are used, including a step that puts `name:` before `uses:`; and no `describe-stacks`. `warn` prints `::warning::` and does not fail. `enforce` makes those findings fail for this caller when `mode` is `enforce`. The default is `enforce`.

## Pin upgrade: Checkov and Semgrep value blocks

`security.yml` has an empty `# template:set` block at the end of the Checkov and Semgrep `with:` inputs. A pin bump has to add both blocks. Leave them empty to keep uploading. A private repository without GitHub Code Security sets `upload: "false"` in both and adds `fail-on-findings: "true"` to the Semgrep block.

## Pin upgrade: deploy role name

`cdk-diff.yml`, `deploy-backend.yml`, `deploy-admin-web.yml`, and `deploy-public-www.yml` assume `GitHubActionsRole` when `DEPLOY_ROLE_NAME` is unset. Each of those files has a workflow `env` block whose `# template:set` is empty in the template. A product that assumes a different role sets one line inside that block:

```yaml
env:
  DEPLOY_ROLE_FALLBACK: GitHubActionsRole
  # template:set
  DEPLOY_ROLE_NAME: YourDeployRole
  # template:end
```

Leave the block empty to keep `GitHubActionsRole`. The block must not contain a sample role name: copying the template's old `ExampleDeployRole` value is what this empty block replaces. The workflow then passes `GitHubActionsRole`, which is also `aws-oidc`'s own default. The pull-request job in `cdk-diff.yml` refuses `AWS_DIFF_ROLE_NAME` when it equals `GitHubActionsRole` or `DEPLOY_ROLE_NAME`, so a product cannot point the diff at its own deploy role.

`deploy-backend.yml` also has a `deploy_confirm` workflow_dispatch input. A product script may require the word `prod` before it deploys a production stack. Products that do not check the input leave it empty. The input is unmarked, so a pin bump has to add it.

A Dependabot pin bump fails workflow conformance until those markers and the `deploy_confirm` input are in the product workflows. Fill the set block or leave it empty. Do not paste a role name that the template does not contain.

`templates` is `off`, `warn`, or `enforce`. For `profile: product`, `warn` and `enforce` compare each file in `templates/workflows/` with `.github/workflows/` of the same name. A template whose first line is `# template:if-present` allows that file to be absent. `# template:if-present <capability>` and `# template:if-present !<capability>` follow the probe in `templates/capabilities.json` in both directions. When the file is present, the marker is ignored and the rest must match. A `# template:set` block may differ. It cannot contain a step, `run:`, `id:`, a comment, a single-quoted scalar, `continue-on-error:`, or `if:`. A marker counts at any indent. A `# template:optional <id>` id is a capability name and may repeat. The block is present when the probe matches and absent when it does not. When it is present, its unmarked lines must match. The blank line that separates an optional block from the next job sits inside the block. A blank line between two steps that stay when the block is omitted sits after `# template:end`. An `lx-software-ltd/actions` pin and its `# main YYYY-MM-DD` comment are not compared. Product names stay out of unmarked template text. A workflow with no template must be listed in `templates/untemplated-workflows.txt`. An `on.*.paths` entry whose literal prefix does not exist is a finding. `warn` prints `::warning::` and does not fail. `enforce` makes a mismatch a finding. The default is `enforce`. `profile: producer` skips the comparison.

## Inputs

| Input | Required | Default | Meaning |
| --- | --- | --- | --- |
| `mode` | no | `enforce` | `enforce` or `warn`. |
| `profile` | no | `product` | `product` or `producer`. |
| `alignment` | no | `enforce` | `warn` or `enforce` for the three product alignment checks. |
| `templates` | no | `enforce` | `off`, `warn`, or `enforce` for the workflow templates. |
| `root` | no | the workspace | Directory to check. |

## Permissions

`contents: read`.
