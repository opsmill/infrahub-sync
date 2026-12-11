The file that you write and register is now called a sync configuration, not a configuration package. This change breaks clients and deployments of earlier alphas:

- The CLI argument `PACKAGE` of `configs register`, `configs version` and `configs check` is now `CONFIGURATION`.
- The API field `package` of `POST /configs`, `POST /configs/{config_id}/versions` and `POST /configs/validate` is now `configuration`. The API answers `invalid_configuration` instead of `invalid_package`.
- The field `package_checksum` of configuration versions, runs and checks is now `configuration_checksum`. The key `package_metadata` of the file is now `configuration_metadata`, so the checksum of every sync configuration changes.
- The example files `examples/*/package.yml` are now `examples/*/sync-configuration.yml`, and the invoke task `netbox.demo-package` is now `netbox.demo-configuration`.
- The Sync API refuses to start on a product database that an earlier alpha created, because that database stores `package_checksum`. Replace it with a new, empty database.
