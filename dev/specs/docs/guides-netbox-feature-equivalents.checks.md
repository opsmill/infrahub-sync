# Checks: NetBox features and their Infrahub equivalents

Page: `docs/docs/guides/netbox-feature-equivalents.mdx`. Second round. Prose sentences only; table cells are in the table pass.

## Subject walk (36 sentences, 2 rewritten)

1 Some features / have no equivalent; 2 you / evaluate, check; 3 Infrahub Sync / carries; 4 adapters / have the source role; 5 registration / refuses; 6 sections / describe NetBox; 7 Nautobot / has Jobs and configuration contexts; 8 custom fields / add attributes; 9 a node / has attributes; 10 a schema extension / adds; 11 you / add the attribute, add the field; 12 a sync / writes; 13 the guide / shows the entry (rewritten from "this page shows"; the link text names the page); 14 NetBox Labs / documents; 15 the Infrahub documentation / describes none (rewritten: a search of the source finds none; kept as a statement of what the sources contain); 16 a search / finds none; 17 you / have options; 18 the example sync configuration / maps, gives; 19 a sync / carries; 20 a Generator / reads, creates; 21 you / can use one; 22 NetBox / follows, shows; 23 Graph Traversal / returns; 24 the paths / pass through; 25 this / is reasoned; 26 a sync / does not carry; 27 NetBox cables / have terminations; 28 the example / comments; 29 NetBox / nests; 30 you / define, can limit; 31 the example / leaves entries commented out; 32 the entries / read fields; 33 Nautobot / arranges; 34 a custom script / is a class; 35 a Nautobot job / is code; 36 Infrahub / has no single feature; and the remaining sentences of the custom scripts, forms and buttons, configuration context and keep sections: a script / creates; Generators / create; Transformations / produce; checks / validate; all three / run; you / choose; a sync / reads; NetBox / shows; a custom link / adds; the demo / gives (kept: a demo can show a user a Streamlit app); a Streamlit app / is separate; a configuration context / is data; Nautobot contexts / merge; you / can keep; the page named / describes.

## Verb walk (22 verbs and expressions listed, 1 replaced)

carries (data across, literal for records the sync writes; kept); draw / drawing (rack elevation; kept); follows a cable (kept, NetBox's own wording); passes through (paths through nodes; kept); leaves entries commented out (kept, literal); nest (NetBox term; kept); keep data in NetBox (kept); run Infrahub next to it (kept); "gives each level its own kind" (kept, literal); "in front of Generators" (replaced by "in front of": the Streamlit app calls Generators in the demo; kept because the Infrahub page says the app makes the capabilities accessible); "ship" none; "reasoned from" (kept, says the claim is an inference); "comes from" (kept, names a source).

## Table pass

Headers: "Feature in NetBox", "Closest mechanism in Infrahub", "Does a sync carry the data?". Each is a noun phrase or a question that names what the column holds. Every cell is one short phrase; the detail is in the section. Cells with no source say "Not known" and have a TODO.

## Naturalness read

Read through once. The seven feature sections do not share one shape: each opens with what NetBox or Nautobot does, then what Infrahub offers, then what to do, in the order the sources allow.

## Corrections ledger

No corrections in this session.
