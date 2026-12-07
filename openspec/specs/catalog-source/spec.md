# catalog-source Specification

## Purpose

Lets a consumer config describe where the models catalog lives, as a local directory, a git repository or an archive link, and have the resolver obtain it reproducibly before resolving.

## Requirements

### Requirement: Catalog configuration section
The resolver SHALL read the catalog settings from the `catalog` section of the config (`location`, `ref`, `path`, `source`, `tokenEnv`), and SHALL fail if the config still contains a `base` section or sets `catalog.schema`.

#### Scenario: Legacy section
- **WHEN** the config has a `base` section
- **THEN** the resolver fails with an error stating that `base` was renamed to `catalog` and `base.repo` to `catalog.location`, and does not read it

#### Scenario: Defaults
- **WHEN** the config has no `catalog` section
- **THEN** the catalog is fetched as a git repository from `https://github.com/epam/ai-dial-resource-catalog.git` at ref `development`, and resource documents are read from the catalog root

#### Scenario: Consumer overrides the default
- **WHEN** the config sets `catalog.location` to `../models-catalog`
- **THEN** that local directory is used and no network access occurs

#### Scenario: Removed schema setting
- **WHEN** the config sets `catalog.schema`
- **THEN** the resolver fails with an error stating that the setting was removed because it was never read

### Requirement: Environment references in catalog settings
The resolver SHALL expand `@{env.NAME}` references in `catalog.location`, `catalog.ref` and `catalog.path` before using them, with the same syntax, escaping and errors as value references, and SHALL NOT expand them in other catalog settings.

#### Scenario: Reference in location
- **WHEN** `catalog.location` is `https://@{env.CATALOG_HOST}/team/catalog.git` and `CATALOG_HOST` is `git.example.com`
- **THEN** the catalog is fetched from `https://git.example.com/team/catalog.git`

#### Scenario: Reference in ref and path
- **WHEN** `catalog.ref` is `@{env.CATALOG_REF}` and `catalog.path` is `@{env.CATALOG_DIR}/`
- **THEN** both are expanded before the catalog is fetched and read

#### Scenario: Unset variable
- **WHEN** a catalog setting references an unset variable
- **THEN** the resolver fails with an error naming the variable and the setting, before any network access

#### Scenario: Expansion precedes source selection
- **WHEN** `catalog.location` is `@{env.CATALOG_URL}` and the variable holds an HTTPS git URL
- **THEN** the source kind is inferred from the expanded value

#### Scenario: Other settings literal
- **WHEN** `catalog.tokenEnv` contains `@{env.X}`
- **THEN** it is not expanded

### Requirement: Source kind selection
The resolver SHALL determine the catalog source from `catalog.source` when set, and otherwise infer it from `catalog.location`: an `https://` URL ending in `.zip`, `.tar.gz` or `.tgz` is an archive, any other `https://` URL is git, an `ssh://`, `git@host:path` or `http://` URL is rejected, and anything else is a local path.

#### Scenario: Inferred git
- **WHEN** `catalog.location` is `https://git.example.com/team/catalog.git` and `catalog.source` is unset
- **THEN** the catalog is obtained as a git repository

#### Scenario: Explicit source overrides inference
- **WHEN** `catalog.location` is an HTTPS URL ending in `.zip` and `catalog.source` is `git`
- **THEN** it is treated as a git repository

#### Scenario: SSH URL rejected
- **WHEN** `catalog.location` is `git@git.example.com:team/catalog.git` or begins with `ssh://`
- **THEN** the resolver fails with an error stating that SSH is not supported and suggesting the HTTPS URL

#### Scenario: Plain HTTP git rejected
- **WHEN** `catalog.location` is an `http://` git URL
- **THEN** the resolver fails with an error requiring HTTPS, so a token is never sent in clear text

#### Scenario: Unknown source
- **WHEN** `catalog.source` is a value other than `local`, `git` or `archive`
- **THEN** the resolver fails with an error naming the value and the supported ones

### Requirement: Local catalog directory
The resolver SHALL resolve a local `catalog.location` relative to the config file's parent directory and use that directory as the catalog root, without fetching. A local location SHALL be a directory.

#### Scenario: Sibling checkout
- **WHEN** `catalog.location` is `../models-catalog` and that directory exists
- **THEN** the resolver reads models from it and performs no network access

#### Scenario: Local archive file
- **WHEN** `catalog.location` is a local path to a file
- **THEN** the resolver fails with an error stating that a local location must be a directory

#### Scenario: Missing directory
- **WHEN** `catalog.location` is a local path that does not exist
- **THEN** the resolver fails with an error naming the path

### Requirement: Git catalog at a pinned ref
The resolver SHALL obtain a git catalog by itself, without invoking a `git` executable, at `catalog.ref`, which MAY be a branch name, a tag or a commit SHA, and use the files at that revision as the catalog root.

#### Scenario: Branch
- **WHEN** `catalog.ref` is a branch name
- **THEN** the models come from the tip of that branch

#### Scenario: Tag
- **WHEN** `catalog.ref` is a tag
- **THEN** the models come from the commit the tag points to

#### Scenario: Commit SHA
- **WHEN** `catalog.ref` is a full commit SHA
- **THEN** the models come from exactly that commit

#### Scenario: No git installed
- **WHEN** no `git` executable is available on the machine
- **THEN** a git catalog is still fetched successfully over HTTPS

#### Scenario: Unknown ref
- **WHEN** `catalog.ref` does not exist in the repository
- **THEN** the resolver fails with an error naming the repository and the ref, and writes no output

### Requirement: Token authentication
The resolver SHALL authenticate HTTPS git access and archive downloads (GitHub and compatible hosts) with a token read from an environment variable, and SHALL NOT write the token to output files, error messages or any process command line.

#### Scenario: Token supplied for git
- **WHEN** `catalog.location` is an HTTPS git URL and the token variable is set
- **THEN** the repository is fetched using that token

#### Scenario: Token supplied for archive
- **WHEN** `catalog.location` is an archive link and the token variable is set
- **THEN** the download request carries `Authorization: Bearer <token>`

#### Scenario: No token set
- **WHEN** the default token variable is not set and `catalog.tokenEnv` is not configured
- **THEN** git and archive requests are made anonymously

#### Scenario: Redirect to another host
- **WHEN** an archive download is redirected to a different host
- **THEN** the token is not sent to that host

#### Scenario: Local directory
- **WHEN** `catalog.location` is a local directory
- **THEN** no token is read

#### Scenario: Custom variable name
- **WHEN** `catalog.tokenEnv` names a variable
- **THEN** the token is read from that variable instead of the default one

#### Scenario: Configured variable unset
- **WHEN** `catalog.tokenEnv` is set and that variable is not set
- **THEN** the resolver fails with an error naming the variable

#### Scenario: Token not leaked
- **WHEN** a fetch fails with a token in use
- **THEN** the error message does not contain the token value

#### Scenario: Token embedded in location
- **WHEN** a token reaches `catalog.location` through an `@{env.NAME}` reference and the fetch fails
- **THEN** the error message shows the location with that value masked

### Requirement: Archive catalog
The resolver SHALL download an archive from `catalog.location`, authenticating as described in token authentication, extract it, and use its content as the catalog root. When the archive has a single top-level directory, that directory SHALL be the root.

#### Scenario: Zip and tarball
- **WHEN** `catalog.location` links to a `.zip`, `.tar.gz` or `.tgz` archive
- **THEN** the models are read from the extracted content

#### Scenario: Unsafe entries
- **WHEN** an archive contains an entry that would extract outside the target directory
- **THEN** the resolver fails with an error and extracts nothing outside it

#### Scenario: Download failure
- **WHEN** the link returns an HTTP error status
- **THEN** the resolver fails with an error naming the URL and status, without the token

### Requirement: Catalog layout
The resolver SHALL resolve `catalog.path` relative to the catalog root (the local directory, the git tree, or the extracted archive after any single top-level directory is unwrapped), SHALL read resource documents from it recursively, and SHALL fail if that directory is absent. `catalog.path` SHALL default to the catalog root. A fetched catalog SHALL NOT persist between runs.

#### Scenario: Path inside fetched tree
- **WHEN** a git catalog is fetched and `catalog.path` is `catalog/`
- **THEN** resource documents are read from `catalog/` and its subdirectories in the fetched tree

#### Scenario: Path inside archive
- **WHEN** an archive has a single top-level directory containing `models/` and `catalog.path` is unset
- **THEN** resource documents are read from that top-level directory, including `models/`

#### Scenario: Archive with several top-level entries
- **WHEN** an archive has more than one top-level entry
- **THEN** nothing is unwrapped and `catalog.path` is relative to the archive root

#### Scenario: Missing catalog directory
- **WHEN** the fetched tree has no `catalog.path` directory
- **THEN** the resolver fails with an error naming the path

#### Scenario: Temporary data removed
- **WHEN** a run finishes, successfully or not
- **THEN** the fetched copy is removed

### Requirement: Token username for git
The resolver SHALL send a git catalog token as HTTP Basic credentials with the username `x-access-token`, which GitHub accepts for personal access tokens, fine-grained tokens and the Actions `GITHUB_TOKEN`. It SHALL NOT send credentials when the configured token variable is unset.

#### Scenario: Token set
- **WHEN** the token variable is set and the catalog is an HTTPS git repository
- **THEN** the request carries Basic credentials `x-access-token:<token>`

#### Scenario: Token variable unset
- **WHEN** the token variable is unset
- **THEN** the fetch is anonymous

#### Scenario: Token not disclosed
- **WHEN** the fetch fails with a token
- **THEN** the error message does not contain the token
