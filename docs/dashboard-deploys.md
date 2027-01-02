# How the dashboard goes live

Merge a dashboard change to `main` and the live dashboard updates itself. Nobody deploys by hand.

The "Deploy dashboard" workflow does this, in order:

1. Runs the dashboard's type check and tests. If one fails, nothing changes.
2. Applies new database changes (`dashboard/migrations`).
3. Puts the new pages live.
4. Opens the sign-in page and asks the dashboard one question. If it doesn't answer, the previous version is put back.

Green means the live dashboard was updated and answered. Red means it was not, and the reason is on the run's page.
To run it again, open the workflow in Actions and press **Run workflow**.

## Good to know

- **Write database changes so that the old pages keep working with them:** add tables and columns, don't rename or remove them. Putting the old pages back does not undo a database change. Cloudflare can take the database back to any moment of the last 7 days, but that also removes everything added since.
- **Deploying a branch by hand:** the next merge replaces it with `main`. If the branch had a database change, the workflow stops instead, until that change is in `main` too.
- **A pull request that needs the dashboard live before its merge** has a gap of a few minutes after the merge, while the workflow runs. Merge it when no video is being made.

## Setting it up, once

The workflow needs the secret `DASHBOARD_DEPLOY_TOKEN`: a Cloudflare account API token from the account that holds the dashboard, with two permissions and nothing else:

- **Edit** on the Worker `autopilot-dashboard`
- **D1 Edit** on the account

Add it with `gh secret set DASHBOARD_DEPLOY_TOKEN --repo rrraiyan/Autopilot` and paste the token when asked.
It also uses `CLOUDFLARE_ACCOUNT_ID_PRANGON`, `DASHBOARD_URL` and `ENGINE_TOKEN`, which are there already.

Anyone who can push to this repository could use the token through a workflow. To switch automatic deploys off, delete the token at Cloudflare.
