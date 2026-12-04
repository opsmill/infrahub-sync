Added the "Adapters" page to the web interface, between "Schedules" and "Credentials". Every signed-in account views the adapters with their active version and where it comes from, filtered by a side column: all adapters, the Sync image, each adapter source and the uploaded files. An administrator does the following on the page, without the CLI:

- installs an adapter version from an adapter source at a tag or a commit, with a check first or without one;
- installs a `.zip`: the page reads it first, sends a source archive to `POST /api/adapters/install/source` and a prebuilt file to `POST /api/adapters/install/file`, and refuses a `.zip` that is neither before any request;
- updates an adapter from its row, with the adapter source, the directory and the tag up to the version filled in;
- adds an adapter source, whose name the page fills in from the address, and opens the install form for that source once it is saved.

A prebuilt file under a reserved name is refused first, then accepted with the explicit option. The page keeps a build job in its address and shows its stages and its result after a change of side entry or a reload. Another account views the list with no install control. The page does not change the token of an adapter source, delete one, change the package index setting, show the history, or make a kept version active.
