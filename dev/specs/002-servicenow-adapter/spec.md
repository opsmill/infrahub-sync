# Feature specification: ServiceNow source adapter

**Created**: 2026-12-24

**Status**: Draft

**Request**: "sync the services themselves if it's possible, the idea is not to have a first draft but have a fully working adapter"

A network team keeps its sites, devices, IP addresses and services in the ServiceNow CMDB, and builds its
automation on Infrahub. The team wants the same records in Infrahub, with their relationships, without typing them
again. The adapter reads ServiceNow and never writes to it. Writing to ServiceNow is a later piece of work.

## What the team can do

### 1. Bring the inventory into Infrahub

The team names the ServiceNow tables to read in a sync project, runs `diff` to view what would change, and runs `sync`.

1. **Given** a CMDB with network devices, servers, locations, companies and product models, **when** the team runs
   `sync`, **then** Infrahub holds a node for each record, with its peers.
2. **Given** a sync that has finished, **when** the team runs `diff` and nothing changed in ServiceNow, **then** the diff is
   empty.
3. **Given** a location with a contact, **when** the team maps `contact.email`, **then** the location node holds the email
   address of the contact.

### 2. View which devices a service depends on

1. **Given** application services linked to devices and servers in `svc_ci_assoc`, **when** the team runs `sync`, **then** each
   application service node has these devices and servers as peers.
2. **Given** CI relationships in `cmdb_rel_ci`, **when** the team runs `sync`, **then** a relationship node links the two items,
   with the type that ServiceNow gives.

### 3. Read any other table through the config

1. **Given** a table that the example does not use, including a custom one, **when** the team adds it to `schema_mapping`,
   **then** its records load with no change to the adapter.

### 4. Learn about bad data before it reaches Infrahub

1. **Given** records with duplicate identifiers, missing values or references to deleted records, **when** the team runs
   `diff`, **then** one error lists the records of that mapping, with their `sys_id` and the reason.
2. **Given** a misspelled field in a query, **when** the team runs `diff`, **then** the run stops. ServiceNow itself
   ignores the condition and returns the other rows.

## Endpoints

The adapter reads one endpoint per table, `GET /api/now/table/<table>`. With OAuth it also sends `POST /oauth_token.do`. [`api-behavior.yml`](api-behavior.yml) holds one entry
for each table of the example, and names the captures that show the behavior.

| Data | Table |
| --- | --- |
| Companies and manufacturers | `core_company` |
| Users, groups and group members | `sys_user`, `sys_user_group`, `sys_user_grmember` |
| Locations | `cmn_location` |
| Product models | `cmdb_model` |
| Network devices, with switches, routers and firewalls | `cmdb_ci_netgear` |
| Servers, with Linux and Windows servers | `cmdb_ci_server` |
| Interfaces | `cmdb_ci_network_adapter` |
| IP networks and IP addresses | `cmdb_ci_ip_network`, `cmdb_ci_ip_address` |
| Business services, application services, service offerings | `cmdb_ci_service_business`, `cmdb_ci_service_auto`, `service_offering` |
| Business applications | `cmdb_ci_business_app` |
| Data centers, computer rooms, racks | `cmdb_ci_datacenter`, `cmdb_ci_computer_room`, `cmdb_ci_rack` |
| Computers, storage, UPS, printers | `cmdb_ci_computer`, `cmdb_ci_storage_device`, `cmdb_ci_msd`, `cmdb_ci_ups`, `cmdb_ci_printer` |
| Virtual machines, clusters and their nodes | `cmdb_ci_vm_instance`, `cmdb_ci_cluster`, `cmdb_ci_cluster_node` |
| Databases and applications | `cmdb_ci_database`, `cmdb_ci_appl` |
| Switch ports and router interfaces | `dscy_switchport`, `dscy_router_interface` |
| Services of the base table | `cmdb_ci_service` |
| Links between services and CIs, and between CIs | `svc_ci_assoc`, `cmdb_rel_ci` |

## Requirements

"Behavior file" is [`api-behavior.yml`](api-behavior.yml). The tests are in `tests/adapters/test_servicenow.py` (A),
`tests/adapters/test_servicenow_client.py` (C) and `tests/adapters/test_servicenow_oauth.py` (O).

| ID | Requirement | Source | Test |
| --- | --- | --- | --- |
| FR-001 | Read a next page while ServiceNow sends a `rel="next"` link, and keep the filter | Behavior file, `pagination` | C `test_page_two_of_a_filtered_read_keeps_the_filter` |
| FR-002 | Refuse a next link to another host, and a next link that repeats | `pagination` | C `test_a_next_link_to_another_host_is_refused`, `test_a_next_link_that_repeats_stops_the_run` |
| FR-003 | Continue after a page with fewer rows than the limit, or none | `cmdb_model_hidden_rows.json` | C `test_a_short_page_does_not_end_the_read` |
| FR-004 | Start each page after the last `sys_id` of the page before it, so a row created or deleted during the read moves no other row out of the read | Live run: rows moved between pages while the table changed | C `test_rows_deleted_and_created_during_the_read_move_no_other_row`, `test_each_part_of_a_query_continues_after_the_last_row` |
| FR-005 | Warn when the account cannot read some rows, and stop when it can read none | `sys_dictionary_no_readable_rows.json` | C `test_rows_that_the_account_cannot_read_are_reported`, `test_a_table_with_no_readable_row_stops_the_run` |
| FR-006 | Stop when a field of the config, including a field of a query, is in no row | `cmn_location_unknown_field.json`, `cmn_location_unknown_query_field.json` | C `test_an_unknown_selected_field_stops_the_run`, `test_an_unknown_field_in_a_query_stops_the_run`, `test_a_query_with_no_result_is_checked_on_other_rows`, `test_the_check_of_the_names_continues_until_a_readable_row` |
| FR-007 | Accept an empty table | Behavior file, `empty_result_is_valid` | C `test_an_empty_table_is_valid` |
| FR-008 | Stop when an answer is not a complete list of rows | Documentation; not captured | C `test_an_incomplete_answer_is_not_an_empty_table` |
| FR-009 | Retry 429, 502, 503, 504 and dropped or timed-out connections, five times in total, after `Retry-After` or a delay of at most 60 s | Default retry policy, `rate_limit` | C `test_statuses_and_connection_failures_share_one_retry_budget`, `test_without_a_usable_retry_after_the_delay_is_capped` |
| FR-010 | Stop with the reset time when `Retry-After` is above `max_retry_after`, 300 s by default | `cmdb_ci_netgear_429.json` | C `test_a_long_retry_after_stops_the_run_with_the_reset_time`, `test_the_retry_after_limit_is_a_setting` |
| FR-011 | Do not retry a TLS error or a refused request | Default retry policy | C `test_a_tls_error_is_not_retried`, `test_a_refused_request_is_not_retried` |
| FR-012 | Read the credentials from the environment, send them over HTTPS only, except to a local address, and keep them out of errors and logs | Repository rules | C `test_missing_credentials_name_the_variable`, `test_invalid_settings_are_refused`, `test_an_error_does_not_show_the_credentials`, `test_logs_hold_no_credentials` |
| FR-013 | Refuse an unknown setting, an option for no schema mapping, a query condition that cannot be understood, and an `order` that is wrong or incomplete before the first request | Skill rule on settings | C `test_invalid_settings_are_refused`, A `test_a_wrong_config_is_refused_before_the_first_request`, `test_building_the_adapter_sends_no_request` |
| FR-014 | Select only the fields that the mapping, its filters and its transforms read | `field_selection` | A `test_only_the_mapped_fields_are_selected`, `test_filters_and_transforms_select_the_fields_that_they_read` |
| FR-015 | Read a table and query that several mappings use once | Skill rule on settings | A `test_a_table_that_two_mappings_use_is_read_once` |
| FR-016 | Map a field of a referenced record with a dotted name, and the label of a value with `.display_value` | Request: the contact of a location | A `test_a_location_holds_the_name_and_email_of_its_contact`, `test_a_device_holds_labels_peers_and_its_address` |
| FR-017 | Load a relationship from a link table | `svc_ci_assoc`, `sys_user_grmember` | A `test_group_members_come_from_the_link_table`, `test_an_application_service_refers_to_configuration_items_of_several_kinds` |
| FR-018 | Resolve a reference to a generic among all loaded kinds | `cmdb_rel_ci` | A `test_relationships_link_two_loaded_items` |
| FR-019 | Load a record before the records of its kind that refer to it, directly or through a generic, and report the references that a loop or the `order` makes impossible | Infrahub writes in load order | A `test_locations_load_after_their_parent`, `test_a_service_refers_to_another_service_in_any_order`, `test_a_loop_loses_one_reference_and_is_reported`, `test_a_reference_to_a_record_that_loads_later_is_reported` |
| FR-020 | Count the records of a mapping that cannot be loaded in one error and name the first 20, or skip them when the config says so and log each at debug level | User story 4 | A `test_records_with_the_same_identifiers_are_all_reported`, `test_invalid_records_can_be_skipped`, `test_a_filter_that_fails_names_the_record` |
| FR-021 | Let the config choose what a reference to a record that is not loaded does: `fail`, `drop` or `skip` | Live run: demo records refer to deleted companies | A `test_the_policy_for_unresolved_references` |
| FR-022 | Never write when ServiceNow is the source | Request: source only. The destination is described in [`003-servicenow-destination`](../003-servicenow-destination/spec.md) | A `test_a_source_never_writes` |
| FR-023 | The shipped example and its generated models give an empty second diff | Skill rule on the shipped config | A `test_second_diff_of_the_shipped_example_is_empty` |
| FR-024 | Stop when the account cannot read a field of a record, instead of loading an empty value | Independent review of the adapter | A `test_a_field_that_the_account_cannot_read_does_not_become_empty` |
| FR-025 | Sign in with OAuth, by client credentials or by user name and password, and replace a token that ServiceNow no longer accepts during the run | Request: "build oauth as well"; `oauth_token_client_credentials.json`, `oauth_token_password.json`, `oauth_token_401.json`, `table_401_bearer.json` | O `test_one_token_serves_all_reads`, `test_an_expired_token_is_replaced_during_the_run`, `test_a_token_that_expires_while_the_first_read_waits_is_replaced`, `test_a_client_recovers_after_a_renewal_that_failed`, `test_a_new_token_that_is_refused_stops_the_run`, `test_a_refused_client_stops_the_run`, `test_errors_do_not_show_the_client_secret_or_the_token` |

## Decisions

- **`sys_id` is the identifier in the example.** Names are not unique in a CMDB: the test data holds one "Server Room" per
  site. A renamed record updates its node. A team that wants names as identifiers changes the `human_friendly_id` of its schema
  and the `identifiers` of the mapping together.
- **The run stops on an unknown field.** The captures show HTTP 200 for it, so the adapter compares the fields of the
  rows with the fields it asked for.
- **A page size of 1000.** On the test instance, 1000 rows of `cmdb_ci_netgear` took about 1 s, and 2000 rows took the same time.
- **Retry limit.** `max_retry_after` keeps the default of 300 s. A team with an hourly limit can raise it in the config.
- **Paging by `sys_id`.** The next link counts rows from the start of the table. When one row is deleted and another is created
  between two pages, that count stays the same and a row is missed without a sign. Asking for the rows after the last `sys_id`
  returned the same rows as one large read for six queries on the test instance, including `^NQ`, `^OR`, related-list queries and
  a table with hidden rows.

## Live results

Measured on 2026-12-24 and 2026-12-25 with the test instance and Infrahub 1.12.5:

- The first `sync` of the 31 kinds of the example wrote 60,405 nodes in 8 min 50 s, with 1.2 GB of memory. Among them are 8,010
  network devices, 2,040 servers, 30,003 interfaces and 10,100 IP addresses. It signed in with OAuth client credentials.
- The `diff` that followed was empty and took 1 min 16 s.
- Both OAuth methods read the 8,010 network devices, waited until the token expired after 60 s, and read them again with a new
  token.
- With the first 15 kinds, nine changes in ServiceNow gave nine changes in the `diff`: a new name, a cleared attribute, a moved device, a cleared location,
  a new status, a service that lost its configuration items, a service that got one, and two new devices. `sync` wrote all of them
  except the cleared location, see below.

## Not covered

- Clearing a relationship that holds one peer. The Infrahub destination does not remove the peer, so user story 1.2 is not met
  for such a record: each `diff` shows it again.
- Writing to ServiceNow, which [`003-servicenow-destination`](../003-servicenow-destination/spec.md) describes.
- Reading only the records changed since the last run: every run reads the tables in full.
- Deleting a node when its record was deleted in ServiceNow, because the Infrahub destination of infrahub-sync does not delete.
- OAuth with a certificate or a signed token (JWT), which needs another Python package.
- `cmdb_ci_vlan` does not exist on the test instance (`table_400_invalid.json`), so no VLAN table is in the example.
