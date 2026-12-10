# Questions: Supported platforms and limits

- Was a server with nothing else installed tested on `arm64`? The nightly deployment test runs on an `arm64` runner (`workflow-nightly-e2e.yml` 255-257), and the page still says only `amd64` was tested on such a server. Does the nightly workflow run on a fixed schedule? Who can answer: the product owner.
- The manual NetBox 4.6.10 run used Infrahub 1.10.6; the code pins 1.11.9. Repeat the manual runs on 1.11.9? (Also in the Notion list.)
