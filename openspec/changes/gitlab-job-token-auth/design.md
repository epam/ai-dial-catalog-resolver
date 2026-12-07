## Context

`_git_username` returns a constant `x-access-token` for any token; dulwich builds the Basic header from it. GitLab selects the job-token check by the username `gitlab-ci-token` and ignores the username for personal and project access tokens.

## Decisions

- **Detect by value equality with `CI_JOB_TOKEN`**, inside `_git_username`. Rejected: a `catalog.tokenUser` key (extra config), matching the variable name (consumer chooses it), sniffing token prefixes (formats vary).
- **Never fall back to `CI_JOB_TOKEN` alone**: sending a credential the consumer did not name to whatever host `catalog.location` names is a leak risk. An empty token is already normalised to anonymous.
- **Archives unchanged** (`Authorization: Bearer`).

## Risks

- The username changes without config; documented in the README and covered by tests.
- The job token may lack access to the catalog project (its job token allowlist); that is a GitLab permission and stays a normal fetch failure with the token scrubbed.
- Verified against a live GitLab only by rerunning a consumer job on the published image.
