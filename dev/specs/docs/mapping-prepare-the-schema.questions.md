# Open questions: prepare-the-schema.mdx

Already raised in the plan (Notion 431228b83025818b8433e058f7561c5f): which loading method the page keeps, and when a destination other than Infrahub is supported. Both stay as TODO comments on the page.

New in this round:

1. Which version of the Marketplace collection `infrahub/traditional-infrastructure-sot` does the NetBox example use? The page states that it defines `LocationSite` and names `BuiltinTag` as a peer. Both statements come from the copy of the collection in `tests/data/nightly_schema/traditional-infrastructure-sot`, not from the live Marketplace. Who can answer: the maintainer of the NetBox example.
2. Does `infrahubctl marketplace get` need an address and a token? The page runs it after the variables are set, as the NetBox demo tutorial does. Who can answer: the Infrahub SDK owner.
3. Is `--wait 120` needed for every collection, or only for the NetBox collection? The only source is the NetBox demo tutorial.
