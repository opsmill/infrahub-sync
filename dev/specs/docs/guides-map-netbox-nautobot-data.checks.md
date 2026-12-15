# Checks: Map NetBox and Nautobot data

Page: `docs/docs/guides/map-netbox-nautobot-data.mdx` (242 lines). Prose only: code blocks and the bullets of the Related pages list are excluded.

## Subject walk (120 sentences, 5 rewritten)

Opening: 1 example configurations / map; 2 installation / defines, holds, needs; 3 you (imperative) / change, add, choose; 4 result / is.
Before you start: 5 you / run; 6 first-sync page / describes; 7 tutorial / runs; 8 you / load; 9 prepare page / describes; 10 NetBox example / maps; 11 Nautobot example / maps; 12 you / check; 13 tested version / is; 14 Nautobot adapter / reads; 15 models / do not map; 16 NetBox example / writes; 17 Nautobot 2.x / has no; 18 sites / are; 19 Nautobot example / writes; 20 entries / use; 21 you / replace; 22 syntax / is described (links).
Map one model at a time: 23 you / add; 24 mapping / is.
Sites: 25 site / is; 26 example / identifies; 27 site / is; 28 location / refers; 29 example / maps; 30 Nautobot / requires; 31 record / fails the run.
Devices: 32 schema / holds; 33 example / has; 34 excerpt / shows; 35 NetBox / allows; 36 identifier / needs; 37 example / filters out; 38 you / choose; 39 example / identifies; 40 Infrahub / identifies; 41 two devices / are a problem; 42 README / describes; 43 complete entries / are.
Interfaces: 44 interface / is identified; 45 mapping / references; 46 plan / leaves out; 47 interface / needs.
Nautobot fields: 48 Nautobot / differs; 49 you / map; 50 record / has; 51 example / maps; 52 you / set; 53 Nautobot / returns; 54 you / see.
Limit a model: 55 filters entry / removes; 56 example / limits; 57 filter / reads; 58 entry / limits; 59 device / has no; 60 filter / removes; 61 filter / affects; 62 plan / leaves out, drops; 63 you / see.
Custom fields: 64 field / is not in; 65 sync / writes; 66 systems / return; 67 path / is; 68 name / is; 69 dictionary / is keyed; 70 documentation / describes; 71 `asset_owner` / stands for; 72 you / add; 73 validation / reports; 74 you / see.
Namespaces: 75 Infrahub / identifies; 76 source / can hold; 77 prefixes / have; 78 namespace / can hold; 79 namespace / has.
NetBox: 80 NetBox / has no; 81 mapping / derives; 82 example / loads; 83 transform / sets; 84 objects / go; 85 entries / are; 86 IpamPrefix entry / uses; 87 two VRFs / give; 88 read / does not fail; 89 plan / lists; 90 prefixes and addresses / have; 91 plan / lists; 92 IpamVRF entry / identifies; 93 plan / lists; 94 VRF / shares; 95 you / derive; 96 you / map, add; 97 you / replace; 98 prefix / is; 99 recipe / has limits; 100 it / covers; 101 entries / have no field (and you remove); 102 IpamVRF entry / uses, plan lists; 103 VRF / gets; 104 ID / belongs; 105 recreated VRF / has; 106 instances / can use; 107 sync / creates; 108 you / see.
Nautobot 2.x: 109 Nautobot / has; 110 you / map, do not derive; 111 example / identifies.
Register: 112 you / register; 113 you / see; 114 you / look; 115 you / see; 116 you / create; 117 plan / can be empty; 118 you / investigate; 119 plan / lists; 120 apply / does not run.

Rewritten after the walk (5): sentence 2 and the opening (the old text made the page the actor: "the mapping needs changes"; kept as an installation that defines things); sentence 41 (a device cannot be a "collision"; now "are a problem in the plan"); sentence 53 (the adapter was the subject of "returns a nested record"; Nautobot is the subject now); sentence 77 (prefixes "collide" became "have the same identity"); sentence 88 (the old text had the run failing; the read does not fail).

## Verb walk (26 verbs and expressions listed, 2 replaced)

1 change; 2 add; 3 choose; 4 run; 5 load (a schema; kept, the docs use it); 6 check; 7 maps; 8 writes (nodes; kept, product term); 9 replace; 10 leaves out (kept, the plan's term); 11 holds (a schema holds a relationship; kept, literal); 12 filters out (kept, product term); 13 identifies; 14 stands for (kept, plain); 15 derive (kept, the sources use it); 16 loads every VRF as a node (kept, literal); 17 sets; 18 go to the default namespace (kept, plain); 19 shares the built-in namespace (kept, literal); 20 drops the references (kept, the NetBox adapter page uses it); 21 removes; 22 keyed by (kept, plain); 23 gives a namespace of its own (kept, literal); 24 belongs to one instance (kept, literal); 25 collide (replaced by "have the same identity"); 26 "fails before a plan exists" (replaced by the code's behavior: the plan lists a problem).

## Naturalness read

Read once from the opening to the related pages. The sections open differently: the models section with a rule, each model with a fact about the source system, custom fields with a rule, namespaces with a definition. Second person is used for actions. The plan "lists" and "leaves out" repeat because they are the plan's own terms.

## Corrections ledger

No corrections in this session.
