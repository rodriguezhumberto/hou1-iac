# Contributing

Use Python 3.12 or newer. Run `make setup` to install pinned tooling and Ansible
collections, then `make check`. Run `make help` for overrides, native fixtures and
focused checks.

[Ansible fixtures](tests/helpers.py) and [Compose fixtures](tests/compose_fixtures.py)
provide local test entry points with disposable inputs.

The [validation workflow](.github/workflows/validate.yml) provisions the native
and browser checks. Update [shard weights](.github/test-durations.json) from
comparable successful CI runs and include the source run URL. Module timers omit
class and module setup.

The [operator guides](docs/README.md) cover live procedures, including the
[separate disposable database migration rehearsal](docs/authentik-upgrade.md#repeat-the-local-rehearsal).
