## What changes

<!-- One or two sentences. Rules, prompt, provider, sample Terraform, fixtures, or pipeline? -->

## Why

<!-- Ticket, finding or request this answers. -->

## Approver checklist

- [ ] All checks green, including **Review gate** (it is the required check)
- [ ] I read the plan review (PR comment, or the job summary of `Plan review (stand-in model)`): **What gets deleted**, **What becomes public**, **Cost change**
- [ ] Every HIGH fact has an answer from the author in this pull request
- [ ] I know the review is advisory: it cannot approve, and I am the one approving
- [ ] If this changes `config/risk-rules.yaml`, `tests/eval/expected.yaml` is updated and the reason is written here
- [ ] If this changes `infra/` or `examples/changes/`, the fixtures were regenerated with `bash scripts/generate-plans.sh`
- [ ] Docs updated (README, runbook, ADR if a design decision changed)
