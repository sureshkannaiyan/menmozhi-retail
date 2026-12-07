# Retail production deployment

This repository deploys production from the validated `main` branch only.

## Automatic deployment after merge

1. A pull request targeting `main` runs the frontend production build and backend Python 3.12 checks.
2. Merge the reviewed pull request into `main`.
3. The resulting `push` event on `main` runs both validation jobs again.
4. The production job runs only when both jobs succeed and the workflow ref is exactly `refs/heads/main`.
5. The deploy job downloads the frontend artifact produced by that same workflow run, packages the checked-out commit, and calls the existing restricted VPS deployer.

Pull-request events are validation-only. Opening, updating, reopening, or closing a pull request never deploys production. Pushes to feature branches also run checks but cannot deploy.

## Manually deploy the current main branch

Manual deployment is available for an authorised repository operator when the automatic main-branch deployment needs to be retried.

### GitHub website

1. Open **Actions → Retail Platform CI and Production Deployment**.
2. Select **Run workflow**.
3. Select branch **main**.
4. Tick **Confirm deployment of the main branch to production**.
5. Start the workflow and monitor both validation jobs before the deploy job.

The workflow checks the ref again inside the deploy job. Dispatching it from any branch other than `main`, or leaving the confirmation unchecked, cannot deploy.

### GitHub CLI

From an authenticated GitHub CLI session with repository Actions write permission:

```powershell
gh workflow run retail-ci.yml --repo sureshkannaiyan/menmozhi-retail --ref main -f confirm_production_deploy=true
```

Inspect the new run:

```powershell
gh run list --repo sureshkannaiyan/menmozhi-retail --workflow retail-ci.yml --branch main --limit 5
gh run view <RUN_ID> --repo sureshkannaiyan/menmozhi-retail
```

## Deployment safeguards retained

- Deployment secrets remain in GitHub Actions secrets: `DEPLOY_HOST`, `DEPLOY_PORT`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, and `SSH_KNOWN_HOSTS`.
- SSH host-key verification remains strict; no insecure host-key bypass is used.
- The existing release archive layout and restricted command `sudo -n /usr/local/sbin/deploy-menmozhi-retail <commit-sha>` are unchanged.
- The production deploy job has a single repository-wide concurrency group so deployments cannot run concurrently.
- The deploy job depends on successful frontend and backend validation and consumes the frontend build artifact from the same run.
- The workflow does not contain production credentials and does not copy or overwrite the VPS `.env`, database, or uploads.

## Failure recovery

- If a validation job fails, fix the code and merge a new reviewed change; production deployment will remain skipped.
- If validation succeeds but deployment fails, inspect the deploy job logs and the VPS restricted deployer's output. Do not rerun an old pull-request run.
- To retry the current production source, use the manual workflow on `main` with the explicit confirmation enabled. This repeats validation before attempting deployment.
- Verify the public `/healthz`, `/readyz`, and storefront endpoints after a successful deployment.
- If GitHub Actions shows a queued run with no jobs, inspect that run separately; do not assume it blocks the validated main-branch workflow.
