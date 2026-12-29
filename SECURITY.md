# Security reporting

Keep suspected vulnerabilities private. If GitHub offers **Report a vulnerability** under the repository's Security tab, use that flow. Otherwise, ask a maintainer for a private reporting channel without describing the issue publicly.

Include the CLI revision, Python version, operating system, expected behavior and a minimal synthetic reproduction. Remove credentials, personal data, real records and sensitive paths.

## Local use

Use a trusted local draft export and input files of bounded size. Avoid directories that another process may change during a check. Schema validation reads records into memory. The CLI does not provide resource isolation.

Inspection returns record content. Validation errors can contain input values. Local reports can contain diagnostics and data from the supplied inputs. Review output before sharing it and store new reports outside the checkout.
