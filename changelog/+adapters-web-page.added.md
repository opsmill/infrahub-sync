Added the "Adapters" page to the web interface, between "Schedules" and "Credentials". Every signed-in account views the adapters with their active version, where it comes from, the number of sync workers that have it ready and an install that a start could not make, filtered by a side column: all adapters and each adapter source. An administrator does the following on the page, without the CLI:

- installs an adapter version from an adapter source at a tag or a commit, with a check first or without one;
- updates an adapter from its row, with the adapter source, the directory and the tag up to the version filled in;
- adds an adapter source, whose name the page fills in from the address, and opens the install form for that source once it is saved.

The page shows the answer of the last install or check above the list. Another account views the list with no install control. The page does not change the token of an adapter source, delete one, or show the history.
