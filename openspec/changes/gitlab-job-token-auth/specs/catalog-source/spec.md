# Spec Delta

## MODIFIED Requirements

### Requirement: Token username for git
The resolver SHALL send a git catalog token as HTTP Basic credentials with the username `gitlab-ci-token` when the token's value equals the `CI_JOB_TOKEN` environment variable, and with the username `x-access-token` otherwise (GitHub accepts it for personal access tokens, fine-grained tokens and the Actions `GITHUB_TOKEN`). It SHALL NOT send credentials, and SHALL NOT use `CI_JOB_TOKEN`, when the configured token variable is unset.

#### Scenario: Token set
- **WHEN** the token variable is set to a value other than `CI_JOB_TOKEN` and the catalog is an HTTPS git repository
- **THEN** the request carries Basic credentials `x-access-token:<token>`

#### Scenario: Job token in any token variable
- **WHEN** the token variable (default, custom `catalog.tokenEnv`, or `CI_JOB_TOKEN` itself) holds the same value as `CI_JOB_TOKEN`
- **THEN** the request carries Basic credentials `gitlab-ci-token:<token>`

#### Scenario: Token variable unset
- **WHEN** the token variable is unset, whether or not `CI_JOB_TOKEN` is set
- **THEN** the fetch is anonymous and `CI_JOB_TOKEN` is not sent

#### Scenario: Token not disclosed
- **WHEN** the fetch fails with a token
- **THEN** the error message does not contain the token
