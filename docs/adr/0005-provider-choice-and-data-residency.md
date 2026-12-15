# 0005. Azure OpenAI in an EU region as the designed provider; adapters for others; facts only leave the runner

- Status: accepted
- Date: 2026-12-05

## Context

The scenario's company runs on Azure in Germany West Central and handles personal data (drive recordings). Sending infrastructure details to a model provider is a data transfer that the security and data-protection people will ask about: where it is processed, whether it is stored or used for training, who can access it. Teams also differ in what they already have: an Azure OpenAI resource, an OpenAI or Anthropic account, or a model behind an internal OpenAI-compatible gateway.

## Decision

- **Designed target: Azure OpenAI**, in an EU region (for example Sweden Central) or as an EU Data Zone deployment, in the company's own subscription. Key authentication through the `LLM_API_KEY` secret, or an Entra ID token (`AZURE_OPENAI_AD_TOKEN`) for people who run the reviewer locally with `az login`.
- **Other adapters behind the same environment variables:** `openai-compatible` (any `/chat/completions` endpoint) and `anthropic` (Messages API). Standard-library HTTP, no SDKs, so there are no extra dependencies to pin or patch.
- **Data minimisation before any provider:** only fact text, resource addresses and counts are sent; resource IDs, GUIDs, tokens, keys, URLs and long encoded strings are replaced; sensitive values never exist past `load_plan` (ADR 0001). The prompt is capped at 12,000 characters.
- The provider is chosen by `LLM_PROVIDER` (repository variable in CI, environment variable locally); the default is `mock`.

## Why

- Azure OpenAI keeps processing in the company's tenant and chosen geography, under the Azure agreement the company already has; Microsoft states that prompts and completions are not used to train the models. Abuse monitoring may still store prompts for a limited time unless the company is approved for modified abuse monitoring: the data-protection review should look at the current terms, and the minimised prompt keeps what could be stored small.
- Facts-only prompts make the provider question smaller for all providers, not just Azure.
- Three adapters cover most setups without an SDK per vendor.

## Consequences

- The runbook (part C) creates an Azure OpenAI resource and deployment from Cloud Shell; model names and regional availability change over time, so it lists the available models instead of hard-coding one.
- Whoever enables `live-llm` takes on the provider's terms, cost and data handling. The repository's CI never calls a real model.
- Workload identity federation (OIDC from GitHub Actions to Entra ID, no stored key) is the better CI authentication and is listed as a next step; it needs an app registration and is out of scope for a repository that must run with zero setup.
