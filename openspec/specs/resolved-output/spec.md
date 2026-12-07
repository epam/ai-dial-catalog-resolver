# resolved-output Specification

## Purpose
Defines where and how resolved documents are written: one flat output directory, one file per resolved document named by kind and name, one format per run, and no stale files left behind.

## Requirements

### Requirement: Output location and format
The resolver SHALL write every resolved document to `output.path` (default `resolved/`), with no subdirectories, in one format for the whole run. The format SHALL be `-f/--format` when given, otherwise `output.format`, otherwise `json`, and SHALL be one of `json`, `yaml`, `tf` and `tf.json`.

#### Scenario: Format from the config
- **WHEN** the config sets `output.format: tf` and no `-f` is given
- **THEN** every file is written as `tf`

#### Scenario: Flag overrides config
- **WHEN** the config sets `output.format: tf` and `-f yaml` is given
- **THEN** every file is written as `yaml`

#### Scenario: Unknown format
- **WHEN** `output.format` is `hcl`
- **THEN** the run fails naming the value and the supported formats

### Requirement: File naming
Each resolved document SHALL be written to `<kind>.<name>.<fmt>`, where `<kind>` is the document's kind in lowercase.

#### Scenario: Model and role
- **WHEN** the Model `alpha.chat` and the Role `user` are resolved as `tf`
- **THEN** the output directory has `model.alpha.chat.tf` and `role.user.tf`

#### Scenario: Shared name
- **WHEN** the Role `admin` and the Model `admin` are resolved as `json`
- **THEN** they are written to `role.admin.json` and `model.admin.json`

### Requirement: Document content
A `json` or `yaml` file SHALL contain the resolved document's `spec` alone, for every kind; `metadata` SHALL NOT be written to it. A `tf` or `tf.json` file SHALL contain one resource of the kind's Terraform resource type, whose `bucket` and `path` attributes come from the document's `metadata`.

#### Scenario: Role as JSON
- **WHEN** the Role `user` with `metadata.path: user` is written as `json`
- **THEN** the file is the role's `spec`, not wrapped in a `user` key and without `metadata`

#### Scenario: Terraform placement
- **WHEN** the same Role is written as `tf`
- **THEN** the resource has `bucket = "platform"` and `path = "user"`

### Requirement: Opt-in pruning of stale output
The resolver SHALL delete nothing from `output.path` unless `output.prune` is `true`; it SHALL default to `false`, and any other value SHALL fail the run before writing output, naming the setting. With `output.prune: true`, after writing it SHALL delete the files that the previous run's manifest, `.resolver-manifest.json` in `output.path`, lists and this run did not write, then write a new manifest listing the files this run wrote. No other file SHALL be deleted.

#### Scenario: Default deletes nothing
- **WHEN** `output.prune` is not set and a file from an earlier run is no longer resolved
- **THEN** the file stays and no manifest is written

#### Scenario: Removed model
- **WHEN** `output.prune` is `true` and a model written by the previous run is excluded in this run
- **THEN** its file is deleted and the new manifest no longer lists it

#### Scenario: Format switch
- **WHEN** `output.prune` is `true`, the previous run wrote `tf.json` files and this run writes `tf`
- **THEN** the `tf.json` files of resolved documents are deleted and only `tf` files remain for them

#### Scenario: First run after enabling
- **WHEN** `output.prune` is `true`, `output.path` holds earlier resolver output and no manifest exists
- **THEN** nothing is deleted and a manifest is written

#### Scenario: Unrelated file kept
- **WHEN** `output.prune` is `true` and `output.path` holds `README.md`, `providers.tf`, a file named like resolver output that the manifest does not list, or a subdirectory
- **THEN** none of them is deleted

#### Scenario: Setting turned off again
- **WHEN** `output.prune` goes from `true` back to `false`
- **THEN** nothing is deleted and the existing manifest is left unchanged

#### Scenario: Invalid value
- **WHEN** `output.prune` is `"yes"`
- **THEN** the run fails naming `output.prune`, and no file is written or deleted

### Requirement: Terraform formats need a Terraform resource
When the format is `tf` or `tf.json` and a resolved document's kind has no Terraform resource, the run SHALL fail before writing any file, naming each such kind and its documents and suggesting a separate config with `output.format: json` or `yaml` for them.

#### Scenario: Application in a Terraform run
- **WHEN** the format is `tf` and an Application `chat-app` is resolved alongside models
- **THEN** the run fails naming `Application` and `chat-app`, and no files are written or pruned

#### Scenario: Same kinds as JSON
- **WHEN** the same config is run with `-f json`
- **THEN** every document, including `chat-app`, is written

### Requirement: Manifest content and safety
The manifest SHALL be a JSON document listing the written file names sorted, with no timestamp, so equal output gives an equal manifest. A manifest entry that is not a bare file name (it has a path separator or is `..`), or a manifest that is not valid, SHALL fail the run before any file is written or deleted. A listed file that no longer exists SHALL be ignored, and a listed symlink SHALL NOT be followed or deleted.

#### Scenario: Deterministic manifest
- **WHEN** the same output is resolved twice with `output.prune: true`
- **THEN** the manifest is byte-identical both times

#### Scenario: Entry with a path
- **WHEN** the manifest lists `../providers.tf`
- **THEN** the run fails naming the entry, and nothing is written or deleted

#### Scenario: Listed symlink
- **WHEN** a file the manifest lists has been replaced by a symlink
- **THEN** the symlink and its target are left in place

#### Scenario: Listed file already gone
- **WHEN** the manifest lists a file that does not exist
- **THEN** the run succeeds and the new manifest omits it

#### Scenario: Failed run
- **WHEN** a document fails to render with `output.prune: true`
- **THEN** no file is written or deleted and the manifest is unchanged
