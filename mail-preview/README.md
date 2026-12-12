# Mail preview

Renders one copy of every customer message, filled with fictional data, or sends those copies to a test inbox. It does not run a business process.

The product workflow has two jobs. `render` checks out the product and runs its export script with no AWS credentials. The script writes `.eml` files and `manifest.json`. This action checks them and writes an HTML gallery. `send` downloads that artifact, assumes a send-only role, and hands each file to SES. It does not check out the product, so no product code runs while AWS credentials exist.

The files use the placeholder recipient `preview@example.com`. `send` sets the SES destination itself and does not read recipients from the file. The artifact, the gallery, the step summary, and the `aws` command line do not contain the test address. The action prints `::add-mask::` for that address before anything else.

The calling job needs `python3` on `PATH`. The action does not install Python. `ubuntu-26.04` provides it. `render` needs a checkout. `send` does not.

## Inputs

| Input | Mode | Default | Meaning |
| --- | --- | --- | --- |
| `mode` | both | | `render` or `send`. |
| `export-command` | render | | Command run from the workspace root. It gets `MAIL_PREVIEW_OUT` and `MAIL_PREVIEW_PLACEHOLDER`. |
| `directory` | both | `$RUNNER_TEMP/mail-preview` | Where the export writes, and what `send` reads. |
| `senders` | both | | Newline list of bare From addresses that may send. |
| `allowed-addresses` | both | empty | Newline list of bare addresses that may appear and are not senders. A From address still has to be in `senders`. |
| `link-hosts` | both | empty | Newline list of hosts allowed in links besides the reserved example domains. |
| `expected-ids` | render | empty | Path to a file with one customer catalogue id per line. `pending <id>` warns instead of failing. |
| `only` | render | empty | Comma list of catalogue ids. Empty means all. A missing id fails. |
| `to` | send | | Test address. The caller passes `secrets.CDK_PARAM_MAIL_PREVIEW_TO`. |
| `region` | send | | SES region. The caller passes `vars.AWS_REGION`. |
| `configuration-set` | send | empty | SES configuration set. |
| `interval-ms` | send | `1100` | Pause between sends. |
| `dry-run` | send | `false` | Run every check and build the requests, but do not call `aws`. The request file is removed either way. |

Outputs are `count`, `manifest`, `gallery`, and `failed` (send only).

`template` is `account`, `transactional`, `letter`, or `newsletter`. Any other value fails. `To` must be the placeholder. `Cc`, `Bcc`, and `List-Unsubscribe` fail. The subject must start with `[staging] ` and be at most 120 characters. `production_subject` is the customer subject. The message subject is that text with the prefix, shortened to 120 characters the same way the kit shortens it. `X-LX-Mail` must be the catalogue id, `env=staging`, and may continue with `; id=<message id>`, which is the form the mail kit writes. `Message-ID`, `In-Reply-To`, `References`, and that `id=` value are checked as message ids. They are not scanned as addresses. Other addresses must be the placeholder, a sender, an `allowed-addresses` entry, or under `example.com`, `example.org`, `example.net`, `.example`, `.test`, or `.invalid`. An address in `allowed-addresses` may appear in `Reply-To` or the body and still cannot be `From`. Links must be `https` on a reserved example domain or a `link-hosts` entry, with no `X-Amz-` or `Signature=` query. A `mailto:` link is checked as an address instead. A text part is required. An HTML part must be under 100 KB, and every image needs `alt`. One file is at most 10 MB, and the files together are at most 25 MB.

`render` writes `index.html` in the directory. Each preview shows the catalogue id, variant, locale, template, From, the production subject, the HTML in a sandboxed iframe with a light and dark toggle, the text part, and attachments. `cid:` images become `data:` URIs. The dark frame sets `color-scheme: dark` and adds the kit's `lx-dark` class on the message's `html` element. Nothing is inserted before the message doctype, so the preview stays in standards mode and the kit's own dark rules apply.

`send` writes one SES v2 request per file under `RUNNER_TEMP`, runs `aws sesv2 send-email --cli-input-json file://<request>`, and deletes the request. The request holds the test address, so it does not stay in the runner's temp folder. `send` waits `interval-ms` between sends, keeps going after a refusal, and fails at the end if any send failed. A refusal keeps the SES error code, such as `AccessDeniedException`, with the test address removed. The step summary lists the catalogue id, variant, production subject, SES message id, and result. `send` runs the same checks again, so a file changed after render is refused before `aws` is called.

## Permissions

`render` needs `contents: read` for the checkout. It has no `id-token` and no AWS credentials. `send` runs after the caller has assumed the send-only role. That role is the IAM boundary: `ses:SendEmail` and `ses:SendRawEmail` only when every `ses:Recipients` value is the test address and `ses:FromAddress` is one of the product's senders.

## Example

```yaml
- name: Render customer mail with fictional data
  uses: lx-software-ltd/actions/mail-preview@<sha> # main <yyyy-mm-dd>
  with:
    mode: render
    export-command: python3 scripts/mail/export_previews.py
    expected-ids: scripts/mail/customer-ids.txt
    senders: news@example.com
    allowed-addresses: support@example.com
```

The workflow template sets up Python with a requirements file and installs that file before the export, because the export imports the product's mail builders. `setup-python` and `aws-oidc` pin the commit on main. The `mail-preview` uses lines stay `<sha>` until this action is on main. A pull-request commit disappears on a squash merge, so it is not a pin.
