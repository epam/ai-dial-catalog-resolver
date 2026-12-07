## 1. Implementation
- [x] 1.1 Choose `gitlab-ci-token` in `_git_username` when the token equals `CI_JOB_TOKEN`
- [x] 1.2 Tests: job token (default, custom and `CI_JOB_TOKEN` variable), other token, token variable unset
- [x] 1.3 README and `docs/ARCHITECTURE.md`

## 2. Verification
- [x] 2.1 `ruff` and `pytest` pass
- [ ] 2.2 Rerun the consumer GitLab job on the published `development` image
