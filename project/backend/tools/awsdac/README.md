# awsdac local tool

Block D pins `awslabs/diagram-as-code` to version `0.24`. The versioned
`dependencies.json` manifest records every supported platform asset and its
SHA-256 digest from the official GitHub release API. Binary files and release
archives are intentionally not committed.

For `awsdac-v0.24_windows-amd64.zip`, the GitHub release API reports:

```text
sha256:94023a4cee7c47bae88807440075f99c8f23b52cd01013a4a169972f48fd1c32
```

Install or verify the correct platform dependency from `project/backend/`:

```powershell
.\scripts\install_awsdac.ps1
```

On Linux or macOS with PowerShell 7:

```sh
pwsh ./scripts/install_awsdac.ps1
```

The installer detects the operating system and CPU architecture, downloads only
the asset declared in `dependencies.json`, verifies SHA-256 before extraction,
and checks `awsdac --version`. Re-running it is idempotent. Use `-Force` to
download and verify the archive again.

The application finds the installed binary for the local platform and also
accepts an explicit verified binary through `AWSDAC_EXECUTABLE`. The Architecture
Agent uses it when creating each revision with AWS topology so that the PNG is
available in the document viewer before approval.

The agent uses the AWS renderer for icons and group placement. It measures the
resulting resource and title bounds, routes connections on a 16-pixel grid, and
validates the routes before saving a PNG. Perpendicular crossings show a gap on
one line so they cannot be mistaken for junctions. The routing runs locally and
can expand crowded rows without invoking the model.

