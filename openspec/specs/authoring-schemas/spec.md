# authoring-schemas Specification

## Purpose
Defines the JSON Schemas for authoring documents (Model, Role, Key, Route, and the Group envelope): their shape, how they are generated from a pinned DIAL Core OpenAPI version plus a hand-written overlay, that they ship in the image, and how to print them.

## Requirements

### Requirement: Schemas per authoring kind
The resolver SHALL provide a JSON Schema (draft 2020-12) for the authoring documents of the kinds `Model`, `Role`, `Key`, `Route`, `Application`, `ToolSet`, `Interceptor`, `Translator`, `Alias` and `Group`. Each schema SHALL require the envelope fields `apiVersion`, `kind` and `name`, SHALL fix `apiVersion` to `catalog.dialx.ai/v1alpha1` and `kind` to its own kind, SHALL accept `labels` only as a map of strings to strings, and SHALL NOT allow top-level fields other than `apiVersion`, `kind`, `name`, `labels`, `metadata` and `spec`. Every schema except Group SHALL require `metadata` with `path`, and the schema of a kind whose placement allows one bucket SHALL accept `metadata.bucket` only as that bucket; the schema of a kind that allows several SHALL accept only those, and one with no bucket rule SHALL also require `metadata.bucket`. Every kind in the resolver's kind registry SHALL have a schema.

#### Scenario: Wrong kind
- **WHEN** a document with `kind: Role` is checked against the Model schema
- **THEN** it does not validate

#### Scenario: Non-string label
- **WHEN** a document has `labels: {tier: 3}`
- **THEN** it does not validate against any schema

#### Scenario: Missing path
- **WHEN** a Translator has a `metadata` without `path`
- **THEN** it does not validate against the Translator schema

#### Scenario: Other bucket
- **WHEN** an Interceptor has `metadata.bucket: public`
- **THEN** it does not validate against the Interceptor schema

#### Scenario: Alias in public bucket
- **WHEN** an Alias has `metadata.bucket: public`
- **THEN** it validates against the Alias schema

#### Scenario: Schema agrees with the registry
- **WHEN** the per-kind bucket rules in the registry and the generated schemas are compared
- **THEN** they allow the same buckets and require the same fields

#### Scenario: Kind without a schema
- **WHEN** a kind is added to the registry with no schema
- **THEN** the test suite fails

### Requirement: Spec shape follows Core
The `spec` of the Model, Role, Key, Route, Application, ToolSet, Interceptor, Translator and Alias schemas SHALL describe the properties of the matching definition in the DIAL Core OpenAPI document of the pinned Core version, plus the resolver-only fields the overlay adds. Each kind's required `spec` properties SHALL be stated by the resolver, not inferred from Core, and SHALL NOT exceed what the Terraform provider requires for the kind unless Core itself rejects the document. Unknown properties SHALL NOT be rejected.

#### Scenario: Unknown property tolerated
- **WHEN** a Model `spec` has a property neither Core nor the overlay describes
- **THEN** the document still validates

#### Scenario: Missing required property
- **WHEN** a Model `spec` lacks a property the overlay lists as required for Model
- **THEN** the document does not validate and the error names that property

#### Scenario: Interceptor endpoint required
- **WHEN** an Interceptor `spec` has no `endpoint`
- **THEN** the document does not validate and the error names `endpoint`

#### Scenario: Translator properties required
- **WHEN** a Translator `spec` lacks `in`
- **THEN** the document does not validate and the error names `in`

#### Scenario: Alias properties required
- **WHEN** an Alias `spec` has no `presentAs`, or no `target`
- **THEN** the document does not validate and the error names the missing property

#### Scenario: Alias target needs a path
- **WHEN** an Alias `spec.target` has no `path`
- **THEN** the document does not validate and the error names `path`

#### Scenario: Application and ToolSet need nothing in spec
- **WHEN** an Application or ToolSet has an empty `spec`
- **THEN** the document validates

### Requirement: Pass-through keys unconstrained
The properties `features`, `defaults`, `defaultHeaders` and `upstreams[].extraData` SHALL accept any mapping, at any depth.

#### Scenario: Arbitrary feature keys
- **WHEN** a Model `spec.features` has `tools_supported: true` and a key Core does not know
- **THEN** the document validates

### Requirement: References and deletes tolerated
Wherever a `spec` property expects a scalar, the schema SHALL also accept an `@{...}` reference string, and every `spec` property SHALL also accept `null`, so a layered document that has not yet had its references expanded, or that deletes a key with `null`, is not rejected for that reason alone.

#### Scenario: Reference in a numeric field
- **WHEN** a Model `spec` has `maxRetryAttempts: "@{env.RETRIES}"`
- **THEN** the document validates

#### Scenario: Delete marker
- **WHEN** a Model `spec` has `endpoint: null`
- **THEN** the document validates

### Requirement: Group schema checks the envelope only
The Group schema SHALL require `apiVersion`, `kind: Group` and `name`, SHALL accept `labels`, `metadata` and `spec`, SHALL accept any mapping as `spec` without checking its fields, and SHALL require nothing inside `metadata`.

#### Scenario: Any group spec
- **WHEN** a Group `spec` holds fields of the target kind, and some that are misspelled
- **THEN** the Group document validates

#### Scenario: Partial metadata
- **WHEN** a Group has `metadata: {path: "models/@{name}"}` and no `bucket`
- **THEN** the Group document validates

### Requirement: Generation from a pinned Core version
The schemas SHALL be produced by a generator from the Core OpenAPI document of one pinned Core version plus a hand-written overlay, and the result SHALL be committed. The pinned version, 0.50.9, SHALL be stated in one place and SHALL equal the Core version of the local development stack. Regenerating SHALL reproduce the committed files exactly. The generator SHALL report the properties added, removed and changed compared with the committed schemas. The overlay MAY also add properties to a kind's spec that Core's definition lacks, each with a reason; adding one SHALL NOT replace or remove a property of Core's definition.

#### Scenario: No drift
- **WHEN** the generator is run for the pinned Core version
- **THEN** the files it writes are identical to the committed schemas

#### Scenario: Version bump report
- **WHEN** the generator is run for a newer Core version in which `Model` gains a property
- **THEN** the written schemas include it, and the run lists it as added

#### Scenario: Pin disagrees with the dev stack
- **WHEN** the pinned Core version differs from the version of the Core image in the development compose file
- **THEN** the test suite fails

#### Scenario: Overlay adds a property
- **WHEN** the overlay lists `externalServices` under Application's `properties`
- **THEN** the Application schema has that property and still has `external_services` from Core's definition

### Requirement: Schemas shipped in the image
The container image SHALL contain every schema file and every module the resolver needs to print and apply them, and SHALL NOT fetch anything to do so.

#### Scenario: Image contents checked
- **WHEN** a runtime module or schema file exists that the image build does not copy
- **THEN** the test suite fails

### Requirement: Printing a schema
`--print-schema KIND` SHALL write the schema for that kind to standard output as JSON and exit with status 0 without reading a config file, fetching a catalog or writing files. `KIND` SHALL be one of `model`, `role`, `key`, `route`, `application`, `toolset`, `interceptor`, `translator`, `alias` and `group`; any other value SHALL be an error listing them.

#### Scenario: Print the Model schema
- **WHEN** the resolver is run with `--print-schema model` in a directory with no config
- **THEN** a JSON Schema for Model documents is written to stdout and nothing else is created

#### Scenario: Print the Alias schema
- **WHEN** the resolver is run with `--print-schema alias`
- **THEN** a JSON Schema for Alias documents is written to stdout

#### Scenario: Unknown kind
- **WHEN** the resolver is run with `--print-schema catalogschema`
- **THEN** the run fails with an error listing the ten accepted names

### Requirement: Upstream authentication shape
The Model and Route schemas SHALL accept an upstream's `authType` either as an object with `type` (`API_KEY`, `BEARER` or `CUSTOM_HEADER`) and `headerName`, as Core 0.50 describes it, or as one of those type names written as a plain string, as earlier Core versions did. `headerName` is documented as required for `CUSTOM_HEADER` and not allowed otherwise.

#### Scenario: Object form
- **WHEN** an upstream has `authType: {type: CUSTOM_HEADER, headerName: X-Api-Key}`
- **THEN** the document validates without a warning

#### Scenario: Legacy string form
- **WHEN** an upstream has `authType: BEARER`
- **THEN** the document validates without a warning

#### Scenario: Unknown type
- **WHEN** an upstream has `authType: {type: BASIC}`
- **THEN** validation reports the value

### Requirement: Application external services
The Application schema SHALL accept `externalServices` as a map from a service name to an object with `displayName`, `description` and `authSettings`, and `allowUserExternalServices` as a boolean, in camelCase, and SHALL keep accepting the snake_case `external_services` and `allow_user_external_services`. `authSettings.authenticationType` SHALL be one of `OAUTH`, `API_KEY`, `NONE` and `DIAL_NATIVE`.

#### Scenario: camelCase accepted
- **WHEN** an Application has `externalServices: {a: {displayName: A, authSettings: {authenticationType: API_KEY}}}` and `allowUserExternalServices: true`
- **THEN** the document validates

#### Scenario: snake_case accepted
- **WHEN** an Application has `external_services: {a: {display_name: A}}`
- **THEN** the document validates

#### Scenario: Wrong shape reported
- **WHEN** `externalServices` is a list, `allowUserExternalServices` is a string, or `authenticationType` is `BAD`
- **THEN** each is reported as a schema violation

### Requirement: External service discovery URL
The Application schema SHALL accept `discoveryUrl` (camelCase) and `discovery_url` (snake_case, from Core 0.50.9) in an external service's auth settings, each as a string.

#### Scenario: Both spellings accepted
- **WHEN** an Application's external service has `authSettings: {authenticationType: OAUTH, discoveryUrl: "https://idp.example"}`, or `discovery_url` in `auth_settings`
- **THEN** the document validates

#### Scenario: Wrong type reported
- **WHEN** `discoveryUrl` is a number
- **THEN** it is reported as a schema violation
