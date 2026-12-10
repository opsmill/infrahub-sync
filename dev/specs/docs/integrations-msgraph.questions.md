# Open questions: Microsoft Graph adapter page

New in this pass:

1. The tag `msgraphsync/v1.0.1` does not exist in `opsmill/infrahub-sync-adapters` (no tags or releases on 2026-12-10, `gh api repos/opsmill/infrahub-sync-adapters/tags`). An install reads a tag or a commit, never a branch, so the install command works only after the tag exists. The release manager can create it. The TODO(release) comment on the page stays.
2. Does `GroupMember.Read.All` give access to fewer group properties than `Group.Read.All`? The earlier page said so; no source in the adapter code or the Microsoft page for the list-members call says it, so this pass removed the claim. The product owner or a Microsoft source can confirm.

Still open from earlier rounds: why teams keep Entra ID data in Infrahub (TODO in the opening), other Microsoft clouds (`AZURE_AUTHORITY_HOST`), the largest tested tenant, the release in which `msgraphsync` can be a destination.
