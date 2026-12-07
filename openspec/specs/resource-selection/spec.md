# resource-selection Specification

## Purpose
Defines how a config chooses which catalog documents of each kind are resolved, through the per-kind sections of the `resources` root section.

## Requirements

### Requirement: Resources root section
The config SHALL configure each kind under `resources.<section>`, where `<section>` is the kind's DIAL Core section name (`models` for Model, `roles` for Role). A `<section>` SHALL accept only `include`, `exclude`, `groups` and `terraform`. An unknown section name or key SHALL be an error naming it.

#### Scenario: Model section
- **WHEN** the config has `resources.models.include.names: [alpha.chat]`
- **THEN** only the catalog Model `alpha.chat` is selected

#### Scenario: Unknown section
- **WHEN** the config has `resources.modles`
- **THEN** the run fails naming `resources.modles` and the supported section names

#### Scenario: Unknown key in a section
- **WHEN** `resources.models` has a key `filter`
- **THEN** the run fails naming `resources.models.filter`

### Requirement: Include and exclude
For each kind, a catalog document SHALL be selected when it matches `include` and does not match `exclude`. Each of them SHALL accept `names` (a list of document names) and `select` (a selector), and a document SHALL match when it matches either one.

#### Scenario: Names or select
- **WHEN** `include` has `names: [a]` and `select: '.labels.provider == "acme"'`
- **THEN** document `a` and every document labelled `provider: acme` are selected

#### Scenario: Exclude wins
- **WHEN** a document matches both `include` and `exclude`
- **THEN** it is not selected

### Requirement: Models selected by default
Model SHALL be the only kind whose catalog documents are all selected when `include` is absent or names nothing. An absent `exclude` SHALL exclude nothing.

#### Scenario: No models section
- **WHEN** the config has no `resources.models`
- **THEN** every catalog Model is selected

#### Scenario: Exclude only
- **WHEN** `resources.models` has only `exclude.select: '.name == "*-reasoning"'`
- **THEN** every catalog Model except those ending in `-reasoning` is selected

### Requirement: Other kinds need an explicit include
For every kind other than Model, no catalog document SHALL be selected unless the kind's section has an `include` with `names` or `select`. An `include` with neither SHALL be an error. To select every document of a kind, a config SHALL use `select: '.name == "*"'`.

#### Scenario: Catalog roles without a section
- **WHEN** the catalog has Role documents and the config has no `resources.roles`
- **THEN** no catalog Role is resolved

#### Scenario: Empty include
- **WHEN** `resources.roles.include` is `{}`
- **THEN** the run fails naming `resources.roles.include` and suggesting `select: '.name == "*"'`

#### Scenario: All of a kind
- **WHEN** `resources.roles.include.select` is `'.name == "*"'`
- **THEN** every catalog Role is selected

### Requirement: Include must match
An `include` that is set explicitly and selects no catalog document SHALL be an error naming the section.

#### Scenario: No match
- **WHEN** `resources.models.include.names` is `[does-not-exist]`
- **THEN** the run fails naming `resources.models.include`

### Requirement: Selector grammar
A selector SHALL be one or more clauses `.<path> == "<value>"` or `.<path> != "<value>"`, joined by `&&` and `||`, with `&&` binding tighter and no parentheses. `*` in a value SHALL match any run of characters. A missing path, or one holding `false`, SHALL compare as the empty string. Anything else SHALL be an error naming the selector.

#### Scenario: Glob
- **WHEN** the selector is `.name == "openai.*"`
- **THEN** `openai.gpt-5.chat` matches

#### Scenario: Precedence
- **WHEN** the selector is `.a == "1" || .b == "2" && .c == "3"`
- **THEN** it matches documents with `a: "1"`, or with both `b: "2"` and `c: "3"`

#### Scenario: False compares as empty
- **WHEN** a document has `labels.flag: false` and the selector is `.labels.flag == "false"`
- **THEN** it does not match

#### Scenario: Unsupported syntax
- **WHEN** the selector is `(.a == "1")`
- **THEN** the run fails with an `unsupported selector` error

### Requirement: Selection applies to the catalog only
`include` and `exclude` SHALL apply only to catalog documents. A standalone document from a resource directory SHALL always be resolved.

#### Scenario: Standalone role
- **WHEN** the resources define a Role and the config has no `resources.roles`
- **THEN** the Role is resolved
