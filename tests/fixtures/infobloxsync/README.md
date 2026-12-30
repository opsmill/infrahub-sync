# Infoblox WAPI fixtures

These are shortened, anonymized GET captures. Filenames match
`dev/specs/002-infobloxsync-adapter/api-behavior.yml`. No source inventory total is
encoded in this fixture set. Every list has been reduced independently; a complete
collection cannot be reconstructed by combining these samples.

Bare lists and ordinary pages retain one captured row. The terminal-page examples
retain small synthetic page sizes: equal-sized pages for the exact-multiple case,
and a shorter final page for the partial case. Request page sizes and invented
cursor tokens were rewritten consistently. Rows, field types, missing values,
empty dictionaries, reference strings, status codes and error shapes are retained.
The invalid-ticket error still echoes its rewritten fixture token.

The fake can replay every named capture, or build small collection reads from the
captured rows. It applies field selection and supported filters, owns cursor state,
requires Basic only for the initial attempt, and simulates cookie reuse. It does
not invent populated EA lists, a container hierarchy or absent source variants.
Fault-injection tests are separate from claims about observed API responses.
