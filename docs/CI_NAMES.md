# CI display-name contract

All resource repositories, including core, ESX addons and standalone resources,
use the same display-name hierarchy. Keep job IDs, `needs`, triggers, permissions,
commands, security thresholds and artifact names unchanged during name migrations.
GitHub displays reusable caller prefixes automatically; they are not extra checks.
Workflow titles may retain the resource name. Caller groups are `Checks`, `Quality`
and `Release`.

| Purpose | Job display name |
| --- | --- |
| CfxLua parsing | `Syntax / CfxLua` |
| Lua lint | `Lint / Lua` |
| Combined web lint, unused-code and optional dependency checks | `Quality / Web` |
| Lua test suite | `Test / Lua / Suite` |
| Reviewed Lua integration suite | `Test / Lua / Integration` |
| Web logic/component suite | `Test / Web / Suite` |
| Browser tests, including Playwright | `Test / Web / Browser` |
| Database suite | `Test / Database / Suite` |
| Dedicated database integration suite | `Test / Database / Integration` |
| Asset validation tests | `Test / Assets / Suite` |
| Combined languages or tests and build | `Test / Mixed / Suite` or `Test / Mixed / Lua + Web Build` |
| Production web build | `Build / Web` |
| Static security analysis | `Security / Static Analysis` |
| CodeQL analysis | `Security / CodeQL` |
| Secret scanning | `Security / Secrets` |
| Dependency vulnerability audit | `Security / Dependencies` |
| Reachability / unused-code report | `Analysis / Code Usage` |
| Translation validation | `Validate / Translations` |
| Packaging | `Release / Package` |
| Combined CFX upload/deployment job | `Release / CFX` |
| Deployment preflight, publication, rollback | `Deploy / Preflight`, `Deploy / Publish`, `Deploy / Rollback` |

Use `Unit` or `Integration` only when the executed suite actually has that scope.
`Suite` explicitly accommodates existing mixed unit/contract/integration tests;
renaming is not a claim of new coverage. Mocked Lua/browser tests are not live FiveM
E2E tests. Preserve the explicit `(tests skipped)` label on manual bypass jobs.
Keep tool names in step names and reports. Security jobs remain blocking according
to their existing policies; a name change never enables scanning or suppresses a
finding. Missing jobs do not mean successful checks.

`script/workflow_names.py` applies supplied names without changing workflow
execution and preserves comments. Its regression tests run with:

```sh
python3 -m unittest discover -s tests -p test_workflow_names.py
```

The `fivem-infra` resource CI monitor understands canonical names and historical
names, preserves individual job links, and keeps dashboard column positions stable.
Previously queued or completed runs retain the workflow names from their commit.
