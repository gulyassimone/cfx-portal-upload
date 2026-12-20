# Deployment inventory

Keep repository selection and resource group paths in a configuration file, not
in one-off bulk-update scripts. Copy `config/deployment.example.json` to
`config/deployment.local.json` and edit the owner, server and groups. The local
configuration is ignored by Git because the Action repository may be public.
Store it in a private infrastructure repository if shared version control is
required. Never put cookies, tokens or private key contents in it.

Each group entry maps same-named repositories and resources to a parent
directory. For example, `[modules]/[systems]` plus `sa_lift` means the intended
resource directory is `<resourceRoot>/[modules]/[systems]/sa_lift`, and the
`DEPLOY_PATH` input is `<resourceRoot>/[modules]/[systems]`. Repositories whose
resource names or groups are not confirmed belong in
`repositoriesWithoutConfirmedGroup`; their paths must not be guessed.

Run the read-only audit from this repository's root:

```powershell
python script/audit-deployment.py --validate-only
python script/audit-deployment.py
```

The audit lists repository secret names and update times, release workflow
evidence, and recent release status. Reports are written under `.local/`, which
is also ignored by Git. GitHub does not return secret values, so this cannot
verify the contents of existing secrets. Workflow evidence is a text inspection,
not execution or a complete YAML interpretation.

The configuration is an inventory only: neither the GitHub Action nor the server
automatically reads it. Editing it does not change secrets, workflows, network
routes or server permissions. This audit tool never writes to GitHub or starts a
deployment.
