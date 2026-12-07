# resource-documents Specification

## Purpose
Defines what a resource document is and how the resolver finds documents in the catalog and in the consumer's resource directories, identifying each one by its kind and name rather than by where the file sits.

## Requirements

### Requirement: Document envelope
Every resource document SHALL be a YAML mapping with `apiVersion`, `kind` and `name`, and MAY have `labels`, `metadata` and `spec`. Any other top-level field SHALL be an error naming the file and the field.

#### Scenario: Complete envelope
- **WHEN** a file has `apiVersion: catalog.dialx.ai/v1alpha1`, `kind: Model`, `name: alpha.chat`, a `metadata` and a `spec`
- **THEN** it is read as the Model `alpha.chat`

#### Scenario: Missing name
- **WHEN** a resource file has no `name`
- **THEN** the run fails with an error naming the file

#### Scenario: Unknown top-level field
- **WHEN** a resource file has a top-level field `placement`
- **THEN** the run fails with an error naming the file and `placement`

### Requirement: Known kinds
A resource document's `kind` SHALL be one of the kinds the resolver supports. An unknown kind SHALL be an error naming the file, the kind and the supported kinds. `Group` SHALL NOT be accepted as a resource kind.

#### Scenario: Unknown kind
- **WHEN** a resource file has `kind: Modle`
- **THEN** the run fails with an error naming the file, `Modle` and the supported kinds

#### Scenario: Group in a resource directory
- **WHEN** a file in a resource directory has `kind: Group`
- **THEN** the run fails with an error saying groups belong in `groupsPath`

### Requirement: Catalog scanning
The resolver SHALL read every `*.yaml` and `*.yml` file under `catalog.path`, recursively and in sorted path order. It SHALL skip files and directories whose names start with `.`. Each document's kind SHALL come from its `kind` field, whatever directory holds it.

#### Scenario: Kind folders
- **WHEN** the catalog has `models/alpha.chat.yaml` with `kind: Model` and `roles/user.yaml` with `kind: Role`
- **THEN** both documents are read with those kinds

#### Scenario: Folder does not decide the kind
- **WHEN** `models/extra.yaml` has `kind: Role`
- **THEN** it is read as a Role

#### Scenario: Hidden files skipped
- **WHEN** the catalog root has `.hidden-ci.yml` and a `.github/` directory
- **THEN** neither is read

#### Scenario: Non-resource YAML
- **WHEN** a non-hidden YAML file under `catalog.path` is not a valid resource document
- **THEN** the run fails with an error naming the file

### Requirement: Unique identity
A document SHALL be identified by its `(kind, name)` pair. Two catalog documents with the same pair, or two documents with the same pair within one resource directory, SHALL be an error naming both files. Documents of different kinds MAY share a name.

#### Scenario: Duplicate in the catalog
- **WHEN** two catalog files both define the Model `alpha.chat`
- **THEN** the run fails naming both files

#### Scenario: Same name, different kinds
- **WHEN** the resources define the Role `admin` and the Model `admin`
- **THEN** both are resolved as separate documents

### Requirement: Resource directory scanning
The resolver SHALL read every `*.yaml` and `*.yml` file under each `resourcesPath` directory, recursively and in sorted path order, skipping names that start with `.`. Filenames and subdirectories SHALL NOT affect a document's kind or name.

#### Scenario: Free file names
- **WHEN** `resources/team/limits.yaml` has `kind: Role` and `name: user`
- **THEN** it is the Role `user`

#### Scenario: Missing directory
- **WHEN** a `resourcesPath` entry does not exist
- **THEN** the run fails with an error naming the absolute path that was tried

### Requirement: Accepted API version
The resolver SHALL accept only `apiVersion: catalog.dialx.ai/v1alpha1`, on every kind. Any other value, including the earlier `models.dialx.ai/v1alpha1`, SHALL be an error naming the file and the accepted value. No deprecation warning SHALL be written.

#### Scenario: Canonical version
- **WHEN** every document uses `catalog.dialx.ai/v1alpha1`
- **THEN** the run succeeds and no warning about `apiVersion` is written

#### Scenario: Earlier version
- **WHEN** a document has `apiVersion: models.dialx.ai/v1alpha1`
- **THEN** the run fails with an error naming the file and `catalog.dialx.ai/v1alpha1`

#### Scenario: Unknown version
- **WHEN** a document has `apiVersion: v2`
- **THEN** the run fails with an error naming the file and the accepted value
