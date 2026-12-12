# Customer mail preview

Zone: yellow in this repository. The product steps include red paths, listed under [Approvals](#approvals). This note stays until each product phase has its own note under that product's `docs/plans/`. Phase 1 does not delete it, because that would drop the phases 2 to 6 brief.

## Goal

Any time, without running a business process, send one copy of every customer message each product can send to a test inbox configured in that product. Each copy is filled with fictional data. Internal mail is never sent. The owner reads the inbox to check that customers get well-designed, well-formatted mail.

A run must not create a booking, an invoice, a payment, a sign-in code, a database row, or a send to anyone but the test inbox.

## What exists today

All of this is on each product's `main` as of 11 Dec 2026.

- `lx-software` `docs/architecture/mail-standard.md` and `mail-catalogue.md` list 38 messages. 19 are customer messages. Each one has a permanent catalogue id (`lx.*`, `std.*`, `es.*`, `fa.*`).
- The mail kit lives in `lx-software` `backend/lambda/admin/mail_kit`. `siutindei`, `evolvesprouts`, and `findingalpha` hold checksummed copies. `model.CUSTOMER` is the Account, Transactional, Letter, and Newsletter templates. `model.INTERNAL` is Notice and Digest.
- The kit already has the safety rule this needs. With `production=False`, `send.send` routes a customer template to the single `staging_to` address, drops Cc, removes every unsubscribe address, prefixes `[staging]`, and stamps `X-LX-Mail: <id>; env=staging`. It returns the raw MIME in `SendResult.raw`.
- `lx-software` `mail_kit/samples_customer.py` and `gallery.py` render the catalogue with fictional data. Those samples are hand-written, not the products' real builders, and they are not copied to the products.
- Evolve Sprouts customer mail is not a kit `Message`. Stored SES templates in `backend/src/app/templates/ses/` are filled and wrapped in `email_shell.py`, and `services/email.py` builds the MIME, with inline images and calendar files.
- Finding Alpha sends internal mail only (`fa.brief.daily`, `fa.job.failed`, `fa.breaker.tripped`). It has nothing to preview.
- The staging address variable differs: `MAIL_STAGING_TO` in `lx-software` and `siutindei`, `STAGING_TEST_EMAIL_ADDRESS` in `evolvesprouts`. This plan does not rename either.

## Design

### Two jobs, and product code never holds AWS credentials

The product workflow `mail-preview.yml` has two jobs.

1. `render` checks out the product and runs the product's export script. That script builds every customer message from fixed fictional data through the product's own builders and writes `.eml` files and a manifest. The action validates them and writes an HTML gallery. The job uploads both as an artifact. It has no `id-token`, no AWS credentials, and no product secrets, so it can also run on pull requests.
2. `send` downloads that artifact, assumes a send-only IAM role, and hands each `.eml` to SES. It does not check out the product, so no product code runs while AWS credentials exist.

The real test address is only an input to `send`. `render` writes a placeholder recipient, `preview@example.com`, into every file. `send` delivers to the real address through the SES `Destination`, which carries the recipients for a raw message. The artifact and the gallery never contain the real address.

Delivery is restricted at three levels:

- The action refuses a file whose `To` is anything but the placeholder, or that has `Cc` or `Bcc`. It also sets the SES `Destination` itself and does not read it from the file.
- The send-only IAM role allows `ses:SendEmail` and `ses:SendRawEmail` only when every value of `ses:Recipients` is the configured test address and `ses:FromAddress` is one of that product's sender addresses.
- The kit staging path drops Cc and unsubscribe addresses before the file is written.

### Contract between the product and the action

The product writes into `$MAIL_PREVIEW_OUT`:

- One `.eml` per preview. Name: `<catalogue-id>--<variant>.eml`. Bytes are the exact MIME the product's send path would produce in staging, attachments included.
- `manifest.json`:

```json
{
  "version": 1,
  "product": "Evolve Sprouts",
  "messages": [
    {
      "file": "es.booking.confirmed--en.eml",
      "catalogue_id": "es.booking.confirmed",
      "variant": "en",
      "locale": "en",
      "template": "transactional",
      "production_subject": "Booking confirmed: Saturday clay"
    }
  ]
}
```

`production_subject` is the subject without `[staging]`, so the gallery shows what a customer sees. `template` is one of the four customer templates. Any other value fails the run.

### Variants

Each customer catalogue id has at least:

- one `default` variant per locale that message supports (`en`, `zh-HK`, `zh-CN`);
- one variant per outcome where the subject or body changes, such as `approved` and `declined` for the Siu Tin Dei decisions;
- one `long` variant with long names, a long title, CJK text, and every optional block filled, to show wrapping and truncation.

### Checks the action runs in both modes

A failure names the file and the rule. It never prints the test address.

| Rule | Why |
| --- | --- |
| `manifest.json` parses, is version 1, and every listed file exists. Every `.eml` in the directory is listed. | One source for the summary and the gallery |
| `template` is a customer template, and `X-LX-Mail` carries the same catalogue id with `env=staging` | Internal mail is never sent. A production-marked message is refused |
| `To` is exactly the placeholder. No `Cc` or `Bcc`. No `List-Unsubscribe` | A preview reaches nobody else, and the test inbox cannot unsubscribe a real recipient |
| The subject starts with `[staging] ` and is at most 120 characters | Kit rule |
| The bare `From` address is in the caller's `senders` list | Same list as the IAM condition |
| Every address in the headers, the text, and the HTML is the placeholder, a `senders` entry, or under `example.com`, `example.org`, `example.net`, `.example`, `.test`, or `.invalid` | Fake data only |
| Every link is `https`. Its host is a reserved example domain or in `link-hosts`. No query has `X-Amz-` or `Signature=` | No real presigned or signed link |
| A text part exists. When an HTML part exists, it is under 100 KB, and every `<img>` has `alt` | Gmail clips HTML above about 102 KB. Images are often blocked |
| One file is at most 10 MB, and all files together are at most 25 MB | Kit attachment rule |
| When `expected-ids` is set, every id in that file has at least one preview | A new customer message without a preview fails |
| `only`, when set, names ids that exist | A typo fails instead of sending nothing |

### Gallery

`render` writes `mail-preview/index.html` from the `.eml` files, not from kit objects, so Evolve Sprouts MIME works too. For each preview it shows the catalogue id, variant, locale, template, `From` display name and bare address, the production subject, the HTML in a sandboxed `iframe` with a light and dark toggle, the text part, and attachments with names and sizes. `cid:` images become `data:` URIs. This follows `lx-software` `mail_kit/gallery.py`. On a pull request the gallery is how a reviewer sees the change, because a pull request never sends.

### Sending

`send` writes one SES v2 request per file under `RUNNER_TEMP` and runs `aws sesv2 send-email --cli-input-json file://<request>`, with `FromEmailAddress` as the bare `From`, `Destination.ToAddresses` as the test address only, `Content.Raw.Data` as the base64 file, and the optional `ConfigurationSetName` and `EmailTags` (`purpose=mail-preview`, `catalogue=<id with dots replaced by underscores>`). The address never goes on the command line. It waits `interval-ms` between sends. The default of 1100 stays under the SES one-per-second minimum rate. It keeps going after a refusal and fails at the end if any send failed. The step summary lists catalogue id, variant, production subject, SES message id, and result. It never lists an address. The action masks `to` with `::add-mask::` before anything else.

## This repository (phase 1)

### Files

- `mail-preview/action.yml`, `mail-preview/README.md`
- `mail-preview/mail_preview.py`, the entry point that runs render or send
- `mail-preview/checks.py`, `mail-preview/gallery.py`, `mail-preview/ses_send.py`. Standard library only, Python 3.12. No `lib/` module unless a second action needs one.
- `fixtures/mail-preview/pass/`: `export.py`, which copies two prepared `.eml` files and a manifest into `$MAIL_PREVIEW_OUT`, plus `expected-ids.txt`
- `fixtures/mail-preview/fail/<case>/`, one per rule: `internal-template`, `cc-header`, `real-recipient`, `production-env`, `no-staging-prefix`, `unsubscribe-header`, `unknown-sender`, `real-address-in-body`, `http-link`, `presigned-link`, `missing-expected-id`, `unlisted-file`, `oversize-html`
- `tests/test_mail_preview.py`: every check, the gallery (including `cid:` rewriting and escaping), the send request shape, the mask line, the interval, a refusal that keeps going and fails at the end, and that the address never reaches stdout, the summary, or argv. `subprocess.run` is patched. No test calls AWS.
- `.github/workflows/test.yml`: `mail-preview-pass` (render, then send with `dry-run: true`) and `mail-preview-fail` (a matrix over the fail cases, each `continue-on-error` and then `test "$OUTCOME" = "failure"`, the same pattern as `api-contract-fail`). Both go into the `test` gate `needs`.
- `templates/workflows/mail-preview.yml`, first line `# template:if-present mail-preview`
- `templates/capabilities.json`: `"mail-preview": "scripts/mail/export_previews.py"`
- `docs/ci-contract.md`: a row in the workflow table and the capabilities table
- `docs/decisions.md`: a "Mail preview" section with the two-job split, the placeholder recipient, and the IAM boundary
- `README.md`: a catalogue row
- `tests/test_workflow_conformance.py` or `tests/test_template_drift.py`: the new template and capability

### Inputs

| Input | Mode | Default | Meaning |
| --- | --- | --- | --- |
| `mode` | both | | `render` or `send` |
| `export-command` | render | | Command run from the workspace root. It gets `MAIL_PREVIEW_OUT` and `MAIL_PREVIEW_PLACEHOLDER` in the environment. |
| `directory` | both | `$RUNNER_TEMP/mail-preview` | Where the export writes, and what `send` reads |
| `senders` | both | | Newline list of bare From addresses that may send |
| `link-hosts` | both | empty | Newline list of hosts allowed in links besides the reserved example domains |
| `expected-ids` | render | empty | Path to a file with one customer catalogue id per line |
| `only` | render | empty | Comma list of catalogue ids. Empty means all. |
| `to` | send | | The test address. The caller passes `secrets.CDK_PARAM_MAIL_PREVIEW_TO`. |
| `region` | send | | SES region. The caller passes `vars.AWS_REGION`. |
| `configuration-set` | send | empty | SES configuration set |
| `interval-ms` | send | `1100` | Pause between sends |
| `dry-run` | send | `false` | Run every check and write the requests, but do not call `aws` |

Outputs: `count`, `manifest`, `gallery`, and `failed` (send only).

### Template workflow

```yaml
# template:if-present mail-preview
name: Mail Preview

on:
  workflow_dispatch:
    inputs:
      only:
        description: "Comma list of catalogue ids. Empty sends every customer message."
        required: false
        default: ""
  pull_request:
    paths:
      # template:set
      # template:end
  push:
    branches: ["main"]
    paths:
      # template:set
      # template:end
  schedule:
    - cron: "30 1 * * 1"

permissions:
  contents: read

concurrency:
  group: mail-preview-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  render:
    runs-on: ubuntu-26.04
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@<sha> # <version>
      - uses: lx-software-ltd/actions/setup-python@<sha> # main <date>
      - name: Render customer mail with fictional data
        uses: lx-software-ltd/actions/mail-preview@<sha> # main <date>
        with:
          mode: render
          export-command: python3 scripts/mail/export_previews.py
          expected-ids: scripts/mail/customer-ids.txt
          only: ${{ inputs.only }}
          # template:set
          senders: ...
          link-hosts: ...
          # template:end
      - uses: actions/upload-artifact@<sha> # <version>
        with:
          name: mail-preview
          path: ${{ runner.temp }}/mail-preview

  send:
    needs: render
    if: github.event_name != 'pull_request' && github.ref == 'refs/heads/main' && vars.MAIL_PREVIEW_ROLE_NAME != ''
    runs-on: ubuntu-26.04
    timeout-minutes: 15
    environment: mail-preview
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/download-artifact@<sha> # <version>
        with:
          name: mail-preview
          path: ${{ runner.temp }}/mail-preview
      - uses: lx-software-ltd/actions/aws-oidc@<sha> # main <date>
        with:
          account-id: ${{ secrets.AWS_ACCOUNT_ID }}
          region: ${{ vars.AWS_REGION }}
          role-name: ${{ vars.MAIL_PREVIEW_ROLE_NAME }}
      - name: Send each preview to the test inbox
        uses: lx-software-ltd/actions/mail-preview@<sha> # main <date>
        with:
          mode: send
          to: ${{ secrets.CDK_PARAM_MAIL_PREVIEW_TO }}
          region: ${{ vars.AWS_REGION }}
          configuration-set: ${{ vars.MAIL_PREVIEW_CONFIGURATION_SET }}
          # template:set
          senders: ...
          link-hosts: ...
          # template:end
```

The schedule is Monday 09:30 Hong Kong time (01:30 UTC). The push and pull-request path filters are value blocks listing the product's mail code, the export script, its fixtures, and this workflow. The workflow is not a required check, so a path filter is allowed. When `MAIL_PREVIEW_ROLE_NAME` is unset, `send` is skipped and `render` still produces the gallery. That matches how `cdk-diff.yml` treats `AWS_DIFF_ROLE_NAME`. The `send` job needs no checkout. `render` applies `only` and `expected-ids`. `send` sends what the artifact holds and runs every other check again.

### Done when (phase 1)

- `python3 -m unittest discover -s tests -v`
- `python3 scripts/check_action_layout.py`
- `python3 scripts/check_pii.py`
- The pass and fail fixture jobs are green on the pull request. No workflow here requests `id-token: write` or calls AWS.
- This note stays in the repository until each product phase has copied its brief into that product's plan note.

### Kept after review

The checks accept the kit header `<catalogue id>; env=staging; id=<message id>`. `Message-ID`, `In-Reply-To`, `References`, and the `id=` part are message ids, not addresses. `allowed-addresses` lists mailboxes that may appear and are not senders. `From` still has to be in `senders`. A `mailto:` link is checked as an address. The manifest `production_subject` must equal the subject with `[staging] ` removed. The dark gallery frame sets `color-scheme: dark` and the `lx-dark` class on the message document, and does not insert a style tag before the doctype. One pass file is generated from the kit samples. The template sets up Python with a requirements value and an install step. `setup-python` and `aws-oidc` pin the commit on main. The `mail-preview` uses lines stay `<sha>` until this action is on main, because a pull-request commit disappears on a squash merge. A refused send keeps the SES error code and then deletes the request file.

## Product phases

Each product phase is a separate pull request in that product, with its own plan note. Order: `lx-software`, then `siutindei`, then `evolvesprouts`. `findingalpha` gets nothing. It has no customer message, so the capability probe stays absent and so does the workflow. When Finding Alpha adds a customer message, it follows the same steps.

### Phase 2: export helper in the kit (`lx-software`)

- Add `mail_kit/preview.py`: a `Preview` dataclass (`variant`, `message`, `delivery`) and `export(previews, out_dir)`. For each preview it sets `delivery.environment="staging"`, calls `send.send(build_mail(...), client=_Capture(), production=False, staging_to=PLACEHOLDER)`, writes `SendResult.raw` to the `.eml`, and adds the manifest row. `_Capture.send_email` records the request and returns a fake id. An internal template raises `MailKitError`. A `SendResult` that is not `ok` raises too, so a broken message fails the export instead of being skipped.
- Tests in `test_mail_kit_preview.py`: the internal refusal, the placeholder recipient, `[staging]`, no unsubscribe header, and manifest rows.
- Update `SHA256SUMS`. Copy the module into `siutindei` and `evolvesprouts` with their checksum files in phase 3. `findingalpha` keeps nine files.

### Phase 3: preview registry and export script (each product with customer mail)

- `scripts/mail/export_previews.py`, which is also the capability probe. It imports the product's registry and calls `mail_kit.preview.export`. Evolve Sprouts writes its own `.eml` files, as described below.
- A registry module next to the senders: `backend/lambda/admin/mail_previews.py` in `lx-software`, and `backend/src/app/mail_previews.py` in `siutindei` and `evolvesprouts`. Each entry calls the same builder production uses, with fictional input. It does not call the flow that runs the builder. A builder that only exists inside a function that also writes a table, calls Stripe or SES, or issues a code is split into a pure `build_*` function and its caller first, in the same pull request, unless that file is red (see [Approvals](#approvals)).
- `scripts/mail/customer-ids.txt` lists every customer catalogue id the product sends. A line `pending <id>` marks one that has no preview yet. The action warns on it instead of failing.
- Fixture data lives in the registry module or in `scripts/mail/fixtures/`. Names, addresses, and links are fictional and under `example.com`, the same style as `samples_customer.py`. The product's `check-pii` hook scans them.
- Product tests in `test_mail_previews.py`:
  - The export with `boto3.client` and `boto3.resource` patched to raise, and with no AWS or Stripe environment variables, writes one file per registry entry. This test is the proof that no process runs.
  - Every `catalogue_id="<prefix>.` literal in non-test source is in `customer-ids.txt` or in an internal list kept in the same test, so a new message must be classified.
  - Every non-pending id in `customer-ids.txt` has a registry entry.
- `.github/workflows/mail-preview.yml` from the template. Pin every `lx-software-ltd/actions` use to one commit on `main` that contains this action, including the subject check that keeps a customer subject the staging rule shortens. An older pin rejects the export. The comment is `# main YYYY-MM-DD`. `send` stays skipped until phase 4 sets the role variable. Pull requests then show the gallery artifact.

Per product:

| Product | Customer ids | Notes |
| --- | --- | --- |
| `lx-software` | `lx.newsletter.confirm` (en, zh-HK), `lx.newsletter.issue`, `lx.billing.invoice`, `lx.billing.reminder`, `lx.leads.parent-confirm`, `lx.leads.provider-handoff`, `lx.outreach.sequence`, `lx.board.reply` | The builders are in `newsletter_mail.py`, `leads_mail.py`, `outreach_mail.py`, `board_letter.py`, and `board_receivables.py`. The invoice preview attaches the real PDF renderer's output for a fictional invoice, if that renderer is pure. Otherwise it attaches a one-page placeholder PDF and the note says so. The outreach preview is the plain bilingual letter with no HTML part. The issue preview uses one fixed fictional issue. |
| `siutindei` | `std.ticket.access-request.decided`, `std.ticket.suggestion.decided`, `std.ticket.feedback.decided` (each approved and declined), `std.auth.sign-in` | `std.auth.sign-in` is `pending`. Its sender, `backend/src/app/auth/passwordless.py`, is red and not on the kit. `.github/**` is refused by the board policy, so a person opens the workflow pull request, not the board agent. |
| `evolvesprouts` | `es.contact.received`, `es.booking.confirmed`, `es.intro-call.confirmed`, `es.guide.ready`, `es.billing.public-invoice`, `es.billing.issued-invoice`, `es.auth.sign-in`, in `en`, `zh-HK`, and `zh-CN` where the template has them | Customer MIME is not a kit `Message`. Split `services/email.py` `send_mime_email_with_optional_attachments` into `build_customer_mime(...) -> bytes` and the send, and have the export write those bytes for each stored template, filled with fictional values, with the calendar file and FPS image attached. Invoice mail fills `templates/ses/invoice_email.py` directly and does not call `customer_billing.py`, which is red and records `email_sent_at`. The invoice PDF comes from `customer_invoice_pdf.py` only if that function is pure (calling it does not edit a red file). Otherwise use a placeholder PDF. |

### Phase 4: send-only role and settings (red in every product)

In each product's CDK app, under `backend/infrastructure/**`:

- Parameter `MailPreviewTo`, filled from the repository secret `CDK_PARAM_MAIL_PREVIEW_TO` with the `FROM_GITHUB_SECRET` placeholder, mapped in `deploy-backend.yml` and `cdk-diff.yml`. `cdk diff` masks an email address, so the value stays out of the log.
- Role `<Product>MailPreviewRole`. It trusts the existing GitHub OIDC provider for exactly the ID-form subject `repo:lx-software-ltd@<org-id>/<repo>@<repo-id>:environment:mail-preview`. The policy allows `ses:SendEmail` and `ses:SendRawEmail` on that product's SES identities, and on the configuration set when one is used, with the conditions `ForAllValues:StringEquals ses:Recipients = MailPreviewTo` and `StringEquals ses:FromAddress` in the product's sender list. Nothing else.
- Optionally, configuration set `mail-preview` with event publishing off, so preview sends are separate in SES metrics.

GitHub settings, by the owner, per product:

- Environment `mail-preview`, with `main` as the only deployment branch and no reviewers
- Repository secret `CDK_PARAM_MAIL_PREVIEW_TO`, the test inbox. Both the deploy and the preview read it, so it is a repository secret and not an environment secret.
- Repository variable `MAIL_PREVIEW_ROLE_NAME`, set after the role deploys. Optionally `MAIL_PREVIEW_CONFIGURATION_SET`.

### Phase 5: first send

- `workflow_dispatch` with `only` set to one id. Check that it arrives, that SPF, DKIM, and DMARC pass in the headers, that the display name is right, and that `X-LX-Mail` says `env=staging`.
- Then a dispatch with every id. Then leave the schedule on.
- If the account's SES is still in the sandbox, verify the test address first. A bounce puts the address on the account suppression list and later sends are dropped, so the test inbox must be a mailbox that exists.

### Phase 6: Siu Tin Dei sign-in (red, separate approval)

Split `send_sign_in_email` in `backend/src/app/auth/passwordless.py` into a pure builder and the send, with a fictional code and link, then remove `pending` from its line. Until then, the Siu Tin Dei run shows one warning for it.

## Approvals

Stop and ask the owner before each of these:

- `templates/workflows/mail-preview.yml` in this repository. It is a template, not a workflow that runs here, but it requests `id-token: write`. The zone map does not list `templates/**`. Treat it as yellow unless the owner says red.
- Every product's `backend/infrastructure/**` change, and the `deploy-backend.yml` and `cdk-diff.yml` parameter mapping (`deploy-*.yml` is red in every product)
- Any edit to `evolvesprouts` `customer_billing.py` or `customer_invoice_pdf.py`, or `siutindei` `backend/src/app/auth/**`. This plan avoids them.
- `siutindei` `.github/**`, which the board policy refuses, so a person does it
- Creating the GitHub environment, secret, and variable, which only the owner can do
- Tagging the phase 1 commit, which only an organisation admin can do

## Invariants

- A run sends only customer templates, only to the test inbox, and only fictional data.
- Product code never runs in a job that holds AWS credentials.
- No address is logged. The real test address is not in the artifact, the gallery, the summary, or any command line.
- The kit staging rule is not changed. The `[staging]` prefix stays, and the gallery shows the production subject.
- Nothing private goes in this repository. Fixture addresses are under `example.com`.
- No `v*` tag is created by a pull request.

## Limits

- A preview tests look and format, not the flow. A bug in how a flow maps its data into a builder is not caught here. The product's existing unit tests cover that.
- The inbox subject has `[staging]` and `To` shows the placeholder. Everything else matches what a customer receives.
- Rendering in specific mail clients (Outlook, Gmail app, dark mode in Apple Mail) is checked by reading the inbox on those clients. A paid rendering service is out of scope.

## Rollback

Each phase reverts on its own. Unset `MAIL_PREVIEW_ROLE_NAME` to stop sends at once. `render` keeps working.

## Open questions

- One test inbox per product, as asked, or one shared inbox set four times? This plan reads one secret per product either way.
- Is weekly on Monday plus every push to `main` that touches mail code the right cadence?
- Should the kit use `[preview]` instead of `[staging]` for these sends? That would be a kit change in `lx-software`, recopied with checksums.
