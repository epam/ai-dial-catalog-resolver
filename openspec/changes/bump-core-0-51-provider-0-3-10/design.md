## Context

The resolver generates its JSON Schemas from one pinned Core OpenAPI and checks Terraform output against one provider export. Both pins move. The Core agent diff (0.50.9 to 0.51.0) and the provider diff (0.3.7 to 0.3.10) are additive for existing kinds, with `Translator.out` required as the only tightening. Core's docs spec at the 0.51.0 tag still says `info.version: 0.51.0-rc.6`; `meta.json` records the tag, not that label.

## Decisions

- **Core 0.51.0, not 0.51.1.** It is what the provider is tested against. 0.51.1 is a later one-line bump plus a regeneration.
- **One schema set, generated from 0.51.0.** Compatibility with Core 0.50.x means only that documents without new fields produce the same output; new kinds or fields against an old Core fail at apply time with Core's own error.
- **Refresh the provider fixture first** (`tests/refresh_provider_schema.sh 0.3.10`). The provider diff was read from docs, so the export is the authority for required attributes and for which fields exist.
- **Prices unchanged.** Core now also accepts plain strings for prices, but the provider still takes rate objects, so Terraform keeps `{rate = "..."}`.
- **Model types** are extended only in `terraform.TYPE_ENUM`; json and yaml already pass the type through.
- **Alias router target** is a prefix entry on the existing `target_path` reference (`routers` to Router); the link works once the Router kind exists (next change). Until then an unmatched value stays literal.

## Risks

- Generated schemas may differ in unrelated definitions (`Pattern` is now a string, `LocalizedValue` lost bogus properties). Review the regenerated diff; fix fixtures that now warn.
- The local Core must be restarted on 0.51.0 before the Core integration tests run.

## Findings during apply

- Core 0.51.0 types each price field as `oneOf [string, PricingRate]`. The overlay's `PricingRate` already accepted a string, so a plain price matched both branches and failed `oneOf`. The overlay `PricingRate` is now object-only, with `ifTrue` and `ifFalse` taking a string or a rate.
- The provider 0.3.8 to 0.3.10 releases were not yet on the Terraform registry; the fixture was exported from the checksum-verified GitHub release zip through a local filesystem mirror (user-approved).
