# npm audit

Runs `npm audit` in each directory. The default level is `high` and the default omit is `dev`. A registry outage, an empty failure, or a killed process (exit 128 or higher, including SIGBUS 135) is retried up to four times. The audit runs with `UV_USE_IO_URING=0`. A finding at the audit level stops at once. A listed directory with no `package.json` fails.

The caller installs dependencies first.

## Inputs

| Input | Required | Default | Meaning |
| --- | --- | --- | --- |
| `directories` | yes | | Newline-separated directories. |
| `audit-level` | no | `high` | `--audit-level`. |
| `omit` | no | `dev` | `--omit`. |

## Permissions

`contents: read`. The audit reaches the npm registry.
