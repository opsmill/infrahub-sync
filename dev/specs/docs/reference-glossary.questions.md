# Questions: Glossary

1. The vocabulary page says `branch-review` and `default-branch` are "the same two choices in the CLI and the API". The CLI options are `--write-to-branch-review` and `--write-to-default-branch` (`infrahub_sync/cli.py` 3368, 3501); the API field `write_target` takes `branch-review` or `default-branch`. The glossary states the CLI options. Should `dev/guidelines/documentation-vocabulary.md` be corrected? Who: the vocabulary owner.
2. Should V2 names ("diff", the CLI keeps a hidden alias of `plan`) have glossary entries? Not added: the vocabulary says not to write "diff". Who: the product owner.
3. `Deleted account <short identifier>` is taken from AGENTS.md and frontend tests; no source page in the docs states it outside the glossary. Who: web interface maintainers, confirm the text.
