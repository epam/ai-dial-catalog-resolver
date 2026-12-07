# apply-ci-verification Specification

## Purpose
Keeps apply's bearer-token path tested end to end in pull-request workflows against a real Core that verifies JWTs, so a Core that ignores tokens cannot make the check pass.

## Requirements

### Requirement: Job scope
The `integration-jwt` job of `.github/workflows/core-integration.yml` SHALL run on pull requests whose head repository is this repository, and on pushes to `development`. It SHALL NOT run for fork or Dependabot pull requests, which get no OIDC token. A failure of the job SHALL block the pull request.

#### Scenario: Same-repository pull request
- **WHEN** a pull request is opened from a branch of this repository
- **THEN** the job runs

#### Scenario: Fork pull request
- **WHEN** a pull request comes from a fork
- **THEN** the job does not run

### Requirement: Throwaway verifying Core
The job SHALL start a fresh Core and Valkey with JWT verification on: keys fetched from the GitHub Actions JWKS URL, issuer matched to `https://token.actions.githubusercontent.com`, a fixed audience, and the role read from the `repository` claim. Only tokens whose `repository` is this repository SHALL have admin rights. It SHALL NOT use `disableJwtVerification`.

#### Scenario: Verification on
- **WHEN** the Core starts for the job
- **THEN** a request without a valid GitHub-issued token is rejected

### Requirement: Apply with the OIDC token
The job SHALL obtain a GitHub Actions OIDC token for the fixed audience, run the resolver from source with `apply.bearerToken` referencing it, and apply a dedicated fixture with fixed resource names. It SHALL NOT delete resources afterwards.

#### Scenario: Applied
- **WHEN** the job runs the resolver with the token
- **THEN** every fixture resource is applied and the exit code is zero

#### Scenario: Read back
- **WHEN** apply finishes
- **THEN** each resource can be read from Core with the same bearer token

### Requirement: Rejection checks
The job SHALL fail unless Core rejects a request with no token and a request with a valid token for a different audience, each with 401.

#### Scenario: No token
- **WHEN** the job reads a resource without an Authorization header
- **THEN** Core answers 401

#### Scenario: Wrong audience
- **WHEN** the job reads a resource with a second OIDC token issued for another audience
- **THEN** Core answers 401
