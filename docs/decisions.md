# Decisions

What still binds. The route that got here is in git history.

## Pins

Callers pin one full commit SHA of this repository. A product repository uses one SHA. The pre-commit `rev` for this repository equals that SHA. The same workflow line carries `# main YYYY-MM-DD`, and that commit is on `main`.

`scripts/bump_pins.py` rewrites the workflow pins, that date comment, and the pre-commit `rev` in a product checkout. It refuses a SHA that is not contained in `main`. Conformance fails when the pins differ, so a bump is one command and one pull request per product repository.

The `lint`, `test`, and `security-summary` gates in this repository pin `lx-software-ltd/actions/require-jobs` at `1a3cca7c38163f8164c262323601c34a4df5b7a4` (`# main 2026-11-20`). They must not use `uses: ./require-jobs`. A local action is loaded from the pull request. Fixture jobs may use `uses: ./require-jobs`.

No `v*` tag is created by a pull request in this repository. `release-tags` blocks update and deletion. `release-tags-create` blocks creation. Organization admin is on the bypass list of `release-tags-create` and is the actor who creates a tag. Dependabot resolves a GitHub Action from a git tag. Once any tag exists, a pinned SHA that has no tag moves to the head of the branch that contains it. The owner tags both pinned commits before any later tag: `133492f777ad088cdd0ef2e3d133843f79c13e93` in the four products, and `1a3cca7c38163f8164c262323601c34a4df5b7a4` for the gates here. A later tag, while either of those commits is untagged, sends that pin to the head of `main`. Callers stay on the full SHA and `# main YYYY-MM-DD`. A manual bump targets a tagged commit. An untagged SHA on `main` is moved to the head of `main` on the next Dependabot run.

The four product `github-actions` entries keep `cooldown.default-days` at 7 and exclude `lx-software-ltd/actions/*`. Dependabot job 1733975152 on `lx-software-ltd/findingalpha`, on 2026-11-27, loaded that cooldown and that exclude. `v0.3.0` (`1084e78870f94997b8c317e2f89895e749e8c242`) had been published the same day. The job logged `Days since release` against cooldown days 7 for `actions/checkout`, `docker/setup-qemu-action`, and `actions/upload-artifact`. For each `lx-software-ltd/actions/*` dependency it logged `Initializing cooldown filter` and then `Latest version is 0.3.0`, and the days-since-release lines stayed on those three third-party actions. dependabot-core writes that line only after the cooldown include check passes. The job created each change in the group `actions-pin`, logged `No dependencies were filtered out`, and opened https://github.com/lx-software-ltd/findingalpha/pull/128, moving the pin from `133492f777ad088cdd0ef2e3d133843f79c13e93` (`v0.2.0`) to `1084e78870f94997b8c317e2f89895e749e8c242` (`v0.3.0`). `GroupDependencySelector` logged that `Dependabot::GithubActions::Version` could not determine the update type for `0.2.0 -> 0.3.0` and left every dependency in the group. This repository's `github-actions` entry sets no cooldown. dependabot-core treats a missing cooldown as 0 days. The product configs, and this repository, put `lx-software-ltd/actions/*` in the group `actions-pin`. The third-party group excludes that pattern, so the pin bump is its own pull request. Dependabot rewrites the workflow SHA and leaves the date comment and the pre-commit `rev` alone. `scripts/bump_pins.py` rewrites those on that pull request before it merges. The same pull request updates the gate SHA named in `AGENTS.md`, `docs/ci-contract.md`, `docs/decisions.md`, and `require-jobs/README.md`.

## Dependabot

Routine Dependabot updates land as one batch pull request per product. `dependabot-batch` reads the open Dependabot pull requests, keeps the ones that are safe to land together, and merges their head commits onto one branch cut from `main`. The gates run once, on that pull request. The owner merges it with a merge commit. That merge is what starts the deploys.

Nothing merges with `github.token`. A merge by that token starts no push workflow, so nothing would deploy.

A major update stays a single pull request, unless the caller adds `major` to `update-types`. A pull request that changes a file under `.github/workflows/` stays a single pull request. The `actions-pin` group stays a single pull request: the default exclude is `lx-software-ltd/actions/*`, and `scripts/bump_pins.py` still runs on that branch before it merges.

A security update omits `update-type` and records `dependency-version`. The level comes from the `from` and `to` versions in that commit. `update-types` then applies as it does for a version update. An entry whose versions cannot be read stays unclassified.

This repository does not open a batch of its own. Its Dependabot updates are `github-actions`. It runs `dependabot-batch.yml` in `report` mode for the five repositories. `land` skips this repository, including when the repository list is `siblings`.

The five measurements were taken on `evolvesprouts` on 2026-11-27. `findingalpha` had no pull request in class `batch`. `evolvesprouts` had three ready candidates, #2346, #2351, and #2356.

`workflow_dispatch` of `lint.yml`, `test.yml`, and `security.yml` satisfied `lint`, `test`, and `security-summary` on #2360. `start-gates` stays `dispatch`.

The `pull_request` runs of Lint, Test, Security Scanning, Lighthouse, and Dependency Submission stayed waiting for approval. The required checks stayed successful. #2360 stayed blocked until a person approved it, because the member merges are authored by `github-actions[bot]` and the ruleset requires an approval for unattributed changes.

`POST /merges` with `github.token` accepted #2346, #2351, and #2356. None were `refused`. `main` already contained `.github/workflows/dependabot-batch.yml`.

The owner merged #2360 with merge commit `efc3c175b9a45276db66f3f2f4cae8d0c811ac16`. GitHub then marked #2346, #2351, and #2356 merged.

This repository's `github.token` read the five-repository report. That run exited 1 because #2360's `test` check did not exist yet. The workflow keeps reporting all five repositories.

## Rulesets

Three organisation rulesets apply here and in the four product repositories.

| Ruleset | What it requires |
| --- | --- |
| `main-protection` | Pull request, exactly 0 approving reviews, deletion and force-push blocked, required checks exactly `lint`, `test`, and `security-summary`. |
| `release-tags` | Update and deletion blocked on `refs/tags/v*`. |
| `release-tags-create` | Creation blocked on `refs/tags/v*`. Organization admin can bypass. |

## Gates

Gate jobs stay in the caller. The job ids are `lint`, `test`, and `security-summary`. A gate has `if: always()`, lists every other job in that file under `needs`, and fails unless those jobs succeeded. A skipped job is a failure. `require-jobs` has no skip allowance.

Lockfile jobs are in `lint.yml` and the Semgrep job is in `security.yml`. The required check names stay `lint`, `test`, and `security-summary`. Semgrep does not skip Dependabot, because a skipped job fails the gate and the scan does not use a token.

`workflow-conformance` defaults to `mode: enforce`, `alignment: enforce`, and `templates: enforce`. `profile: producer` skips alignment and the template comparison.

## Versions and credentials

Node is major version 26. Python is 3.12. Linux jobs use `ubuntu-26.04`. macOS jobs use `macos-26`.

A name has one level.

Organization. One value every product reads. The five are `AWS_ACCOUNT_ID` (secret), `AWS_REGION`, `CDK_BOOTSTRAP_QUALIFIER`, `CDK_PARAM_FILE`, and `APPLE_TEAM_ID`. No other name has the same value in two repositories.

Environment production. A secret whose every reader declares `environment: production`. The environment allows main only.

Environment staging. A secret whose every reader declares `environment: staging`. The environment needs a branch policy first.

Repository secret. A job with no environment reads it, or both environments read it.

Repository variable. Anything the site publishes or the client bundle contains, and other non-credential settings. This includes the Google Maps key.

A CloudFormation parameter filled from the parameter file is named `CDK_PARAM_` plus the parameter name in upper snake case. The workflow maps that name into the environment, and the file holds a placeholder, `FROM_GITHUB_SECRET` or `FROM_GITHUB_VAR`, plus the same name. The file never holds the value. A client value keeps its framework prefix, `NEXT_PUBLIC_` or `VITE_`. Two stacks that share one parameter name need a distinguishing env name. findingalpha has that case for `WafWebAclArn`.

`AWS_ACCOUNT_ID` is an organization secret. Callers pass `secrets.AWS_ACCOUNT_ID` only. An action cannot read `secrets` or `vars`. The account id is not written in this repository.

## Deploy

`evolvesprouts` and `siutindei` must not run `cdk bootstrap` on every backend deploy. Bootstrap rewrites the CDK output, including zip timestamps, before the asset hash, so the next deploy updates every Lambda. Bootstrap stays in the manual `cdk-bootstrap.yml`. A deploy uses `cdk-bootstrap-check`, which reads the SSM version and does not bootstrap. A CDK upgrade that needs a newer bootstrap stack fails the deploy until someone runs that manual workflow. That failure is the intended trade-off.

`cdk-diff.yml` has two jobs in every product. `diff` runs on main, not on a pull request, selects `environment: production`, and assumes `GitHubActionsRole`. `pull-request` assumes the role named by `AWS_DIFF_ROLE_NAME`, and only when that variable is set. Until the variable is set, the pull request warns and does not call AWS. Manual diffs from a branch other than main are gone, because `production` allows main only. Diff and deploy then see the same variables.

A `# template:optional` id is a capability in `templates/capabilities.json`. The block is present exactly when that capability's probe path exists, and the same id may repeat in one file. `# template:if-present <capability>` follows the probe in both directions. Value blocks hold values only. Product names stay out of unmarked template text.

The workflow step that refuses `GitHubActionsRole` is not a security boundary. A pull request can edit the workflow. The boundary is IAM. `GitHubActionsRole` must not trust `pull_request`. The role named by `AWS_DIFF_ROLE_NAME` is read-only and trusts only `pull_request`. This repository cannot create those roles.

`cdk diff` masks the account id and any email address in the log and the step summary. A parameter value that is not an email is still printed. A public repository must not put personal data in such a value.

`cdk-deploy` takes a plan JSON and a parameters file. The file is either prefixed JSON or plain JSON. `plan-file` is that same JSON on disk. `{NAME}` in `extra-args` expands from the caller environment. An empty value stays in the argument. A name that is not set fails the deploy. A plan may set `aliases`. The whole `stacks` string is one alias when it matches. `cdk-diff` reads the same plan through `lib/cdk_plan.py` and does not import `cdk-deploy`. The design is `docs/architecture/cdk-deploy.md`.

`cdk diff` defaults to a change set. An omitted parameter is not sent with `UsePreviousValue`, so a template default replaces the deployed value. A parameter with no default makes the change set fail, and the default method then falls back to a template diff. Deploy keeps the previous value when a parameter is omitted. Diff and deploy pass the same explicit parameters. `cdk-bootstrap` runs the manual bootstrap. Deploys still use `cdk-bootstrap-check` and do not bootstrap. `cfn-stack-outputs` can mark keys optional, and can report a stack that does not exist. Access denied still fails.

`s3-cloudfront-deploy` reads the bucket and distribution from stack outputs when `stack` and `region` are set. The reader is `lib/stack_outputs.py`. A missing distribution output warns and skips invalidation. A missing bucket output fails.

`lighthouse-ci` writes its runtime config under `RUNNER_TEMP` and deletes it after the run. When `bypass-secret` is set, `ci.upload.target` is `filesystem`, so autorun does not upload the report to temporary-public-storage. The action also removes `x-staging-bypass` from `.lighthouseci`, because a Lighthouse result can copy request headers into the report that a public artifact uploads.

`setup-flutter` installs Flutter 3.50.1 through the pinned `subosito/flutter-action`. An empty version fails before that action runs.

## Labels

`sync-labels/labels.json` is the shared catalogue for this repository and the four product repositories. It holds the GitHub defaults plus `dependencies`, `ci`, `infrastructure`, and `mobile`. `mobile` is colour `0e8a16` and description "Flutter app", the value already on `evolvesprouts` and `siutindei`. The action creates a missing label and updates colour, description, and letter case. A label that is not in the catalogue stays, so a product label such as `lambda` or `board-ready` remains on that product.

This repository and the four product repositories each run `sync-labels.yml` and apply the catalogue to themselves. `github.token` writes the calling repository. `siblings` remains the local command when `gh` can write issues on each repository.

## Denylist

`scripts/pii-denylist.sha256` is the organisation list. It holds the 31 digests approved on 20 Nov 2026. No plaintext. The checker loads that file from its own checkout and applies it in all five repositories, including `lx-software`. A product may add digests in its own `scripts/pii-denylist.sha256`. A missing product file adds nothing. The published owner name in `lx-software` stays in `apps/public_www/src/content/site.json`. `.json` is not scanned, which is why that name stays allowed.

## API

The four product repositories serve one API. The rules are [`docs/api-contract.md`](api-contract.md).

The token audience is `/v1/partner`. A token is sent as `Authorization: Bearer <token>`. JSON field names are snake_case. Website routes live under `/v1/public/`, and a site calls them through the prefix `/api`. `siutindei` names its API hostname with `ApiCustomDomainName`. There is no notice period for a caller the owner deploys. That caller changes on the day the server changes.

Three things keep working across that day: a link inside an email that was already sent, a callback address held in a provider's dashboard until the owner changes it there, and a public website build that is live until the next build is promoted. The token validates under either header for one deploy, and the holder changes the path on the deploy day. The removal is the next pull request in each product.

Routes under `/v1/public/` are listed one by one in API Gateway. A route that appears in a sent email is never removed.

## Mail preview

`mail-preview` is two jobs. `render` checks out the product and runs its export script with no AWS credentials. The script builds every customer message through the product's own builders. The action checks the files and writes an HTML gallery. `send` downloads that artifact, does not check out the product, assumes a send-only role, and sends each file through SES.

Every file uses the placeholder recipient `preview@example.com`. `send` sets the SES destination to the test address and does not read recipients from the file. The artifact, the gallery, the step summary, and the command line do not contain that address.

The send-only role allows `ses:SendEmail` and `ses:SendRawEmail` only when every `ses:Recipients` value is the configured test address and `ses:FromAddress` is one of that product's sender addresses. The action refuses any other `To`, and any `Cc` or `Bcc`. The kit staging rule still drops Cc and unsubscribe addresses before the file is written. The `[staging]` prefix stays. The gallery shows the production subject. That is the customer subject, before the staging prefix. The message subject is that text with the prefix, shortened to 120 characters the same way the kit shortens it: the last character becomes `…` when the prefixed text is longer. Addresses that appear in a message and never send, such as a support mailbox, are a separate list. They are not senders. `Message-ID`, `In-Reply-To`, `References`, and the `id=` part of `X-LX-Mail` are message ids. The dark preview uses the message's own dark styles.

Each product stores the test inbox in its own repository secret, `CDK_PARAM_MAIL_PREVIEW_TO`, and its workflow reads that secret.

The workflow runs on `workflow_dispatch` and on a pull request that changes that product's mail paths. `send` runs when the dispatch is from `main` and `MAIL_PREVIEW_ROLE_NAME` is set. A pull request renders the gallery. A dispatch from another branch renders the gallery. `cancel-in-progress` is true for a pull request, so a later pull request replaces the running render. A dispatch waits. The concurrency group keeps the running job and one waiting run, and a later dispatch replaces the waiting run.
