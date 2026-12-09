# Checks: Map NetBox and Nautobot data

Page: `docs/docs/guides/map-netbox-nautobot-data.mdx`. Sentences in prose only (code blocks, tables and link lists excluded).

## Subject walk (88 sentences, 7 rewritten)

1 example configurations / map; 2 installation / has; 3 mapping / needs; 4 you (imperative) / change, add, choose; 5 the result / is; 6 you / run; 7 you / start; 8 you / load; 9 NetBox example / maps; 10 Nautobot example / maps; 11 you / check; 12 tested version / is; 13 adapter / reads; 14 models / do not map; 15 NetBox example / writes; 16 Nautobot 2.x / has no; 17 sites / are; 18 Nautobot example / writes; 19 entries / use; 20 you / replace; 21 syntax / is described (links); 22 you / add; 23 a mapping / is; 24 a NetBox site / is; 25 example / identifies; 26 a Nautobot site / is; 27 location / refers; 28 example / maps; 29 Nautobot / requires; 30 record / fails the run; 31 NetBox device / has; 32 schema / holds; 33 example / has; 34 devices / use; 35 excerpt / shows; 36 NetBox / allows; 37 identifier / needs; 38 example / filters; 39 you / see; 40 interface / is identified; 41 mapping / references; 42 Nautobot / differs; 43 status / is; 44 fields / use; 45 custom fields / are; 46 filters entry / removes; 47 example / limits; 48 custom field / is not in the mapping; 49 NetBox / returns; 50 path / is; 51 sync / writes; 52 `asset_owner` / stands for; 53 you / add; 54 Infrahub / identifies; 55 source / can hold; 56 prefixes / collide; 57 namespace / can hold; 58 NetBox / has no; 59 mapping / derives; 60 example / loads; 61 transform / sets; 62 objects / go; 63 IpamPrefix entry / uses; 64 two VRFs / produce; 65 run / fails; 66 VRF named default / shares; 67 you / derive; 68 NetBox / does not repeat; 69 you / replace; 70 prefix and address entries / use; 71 recipe / has limits; 72 IpamVRF entry / uses; 73 VRF / gets; 74 ID / belongs; 75 recreated VRF / has; 76 two instances / can use; 77 sync / creates; 78 you / see; 79 Nautobot 2.x / has; 80 you / map; 81 example / identifies; 82 you / do not derive; 83 source / separates; 84 VRFs / collide; 85 you / register; 86 you / see; 87 you / look; 88 plan / lists.

Rewritten after the walk (7): sentence 3 and the opening (the page was the actor); the sentence "This page changes a mapping" (page as actor); the device-name sentence (a device "does not have an identifier" gave the subject a property it lacks); sentence 42 (three places named); sentence 57 (the VRF analogy was a figure of speech); sentence 77 (an identity cannot create nodes); sentence 86 (sections do not describe commands).

## Verb walk (20 verbs and expressions listed, 2 replaced)

1 change; 2 add; 3 choose; 4 start from; 5 load; 6 check; 7 holds (a schema holds a relationship: literal, kept); 8 collide (the sources use it for a duplicate identity: kept); 9 derive (the sources use it: kept); 10 go to the default namespace (kept, plain); 11 stands for (kept); 12 gets a namespace of its own (kept, literal); 13 shares the built-in namespace (kept, literal); 14 belongs to one instance (kept, literal); 15 creates new nodes beside the old ones (kept, literal); 16 leaves out (kept); 17 removes records (kept); 18 keep apart (kept, literal); 19 plays the role of (replaced by "Like a VRF, a namespace can hold the same address once"); 20 does not have an identifier (replaced by "NetBox allows a device without a name, and the identifier needs a name").

## Naturalness read

Read through once. The three entry sections for models open with a definition or a fact about the source system, not the same construction. Second person is used for actions.

## Corrections ledger

No corrections in this session.
