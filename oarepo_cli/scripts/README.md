# oarepo-cli runner scripts

These scripts are convenience wrappers around oarepo-cli commands. When copied to a library/repository,
the script will automatically upon the first run:

- create a .tools virtualenv
- install the oarepo-cli version allowed by the `OAREPO_CLI_VERSION` line at the top of the script
  (edit it to switch major versions; the next run reinstalls `.tools`)
- run the specified oarepo-cli command

In subsequent runs, the virtualenv will be reused.

The oarepo-cli major version equals the OARepo RDM major version (oarepo-cli 14 for RDM 14,
15 for RDM 15, ...); within a major version, oarepo-cli changes are backwards compatible.

## Library runner

When creating a new library, please copy the `library_run.sh` script to the root of your repository and rename it to `run.sh`.

## Repository runner

The repository installer will automatically copy the `repository_run.sh` into the `run.sh` script when the repository is installed.
