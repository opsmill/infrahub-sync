# Feature specification: ServiceNow destination adapter

**Created**: 2026-12-31

**Status**: Draft

**Request**: "the destination adapter to write from infrahub to service now", "something that you feel like is ready for production"

A network team decides in Infrahub which devices exist and what their status is. The people who plan changes work in
ServiceNow, and a change request there must refer to the same devices. The team wants the records in ServiceNow to follow
Infrahub, without typing them again and without changing records that other people own.
[`002-servicenow-adapter`](../002-servicenow-adapter/spec.md) describes the other direction.

## What the team can do

### 1. Put a device in maintenance

1. **Given** a device that a sync wrote to ServiceNow, **when** the team sets its status to maintenance in Infrahub and runs
   `sync`, **then** the status of its configuration item is `In Maintenance`, and nothing else changes.
2. **Given** the end of the maintenance, **when** the team sets the status back and runs `sync`, **then** the same configuration
   item is `Installed` again.

### 2. Keep the inventory of ServiceNow up to date

1. **Given** sites, devices, interfaces, IP addresses and services in Infrahub, **when** the team runs `sync`, **then** ServiceNow
   holds a record for each, with its references.
2. **Given** a sync that has finished, **when** the team runs `diff` and nothing changed, **then** the diff is empty.
3. **Given** a device that got another name in Infrahub, **when** the team runs `sync`, **then** the same record gets the new name.

### 3. Leave the records of other people alone

1. **Given** records that no Infrahub node matches, **when** the team runs `sync`, **then** they stay as they are.
2. **Given** fields that the mapping does not name, **when** the team runs `sync`, **then** they keep their value.
3. **Given** a device that was deleted in Infrahub, **when** the team runs `sync`, **then** its record stays, unless the
   configuration asks to retire or delete it.

### 4. Learn about each record that ServiceNow did not store

1. **Given** a value that ServiceNow cuts, ignores or refuses, **when** the team runs `sync`, **then** the run fails and names the
   record, the field and both values. The other records are written.

## Requirements

"Behavior file" is [`api-behavior.yml`](api-behavior.yml). The tests are in `tests/adapters/test_servicenow_destination.py`, and
run against `tests/adapters/servicenow_instance.py`, a ServiceNow in memory that repeats the behavior file.

| ID | Requirement | Source | Test |
| --- | --- | --- | --- |
| FR-001 | Write configuration items through the identification API and other records through the Table API, and let the config choose | Decision for this work | `test_the_inventory_is_written_with_its_peers_and_a_second_diff_is_empty`, `test_the_error_says_how_to_write_a_class_without_identification_rule` |
| FR-002 | Give an empty diff after a sync, also when ServiceNow stores a number in another form | User story 2 | `test_a_second_sync_writes_nothing`, `test_two_forms_of_one_number_are_the_same`, `test_two_texts_that_look_like_one_number_are_different`, `test_a_number_that_servicenow_stores_in_another_form_finds_its_record` |
| FR-003 | Send only the fields that differ, clear a field whose value is gone, and leave the fields that are not mapped | User stories 1 and 3 | `test_the_start_of_a_maintenance_changes_the_status_only`, `test_a_value_removed_in_infrahub_is_cleared`, `test_fields_that_are_not_mapped_stay_as_they_are` |
| FR-004 | Find the record of a renamed node by the ID in `id_field` | User story 2 | `test_a_renamed_device_stays_the_same_record`, `test_two_devices_that_swap_names_keep_their_records`, `test_a_node_does_not_take_the_record_of_a_node_that_is_left_out` |
| FR-005 | Stop before the first write when several records match a node, a peer is missing or a value has no translation | User story 3 | `test_several_records_with_the_identifiers_of_a_node_stop_the_sync_before_any_write`, `test_a_missing_peer_stops_the_sync_before_any_write`, `test_a_value_without_a_translation_stops_the_sync_before_any_write`, `test_a_generic_does_not_find_a_node_of_a_kind_that_does_not_implement_it` |
| FR-006 | Ask ServiceNow which record it would write, and refuse a new node that it matches with a record the diff did not match | Behavior file, `dry_run` | `test_a_device_that_servicenow_takes_for_another_one_is_refused`, `test_two_devices_with_one_serial_number_stop_the_sync_before_any_write` |
| FR-007 | Read each record after writing it, and report the values that differ | `stored_without_an_error` | `test_a_text_that_servicenow_cuts_is_reported`, `test_a_value_that_servicenow_ignores_is_reported`, `test_a_field_that_does_not_exist_is_reported_for_an_empty_table` |
| FR-008 | Write the other records when one is refused, and name the records that depend on it | User story 4 | `test_a_refused_record_does_not_stop_the_others_and_its_children_are_named`, `test_one_record_that_breaks_the_request_does_not_stop_the_others` |
| FR-009 | Create no record twice when an answer is lost or a sync stops in the middle | Behavior file, `sys_id_chosen_by_the_client` | `test_a_temporary_failure_creates_no_record_twice`, `test_a_sync_that_stops_in_the_middle_can_run_again`, `test_a_relationship_that_appeared_since_the_diff_is_not_created_twice`, `test_a_record_that_left_the_query_is_not_created_again` |
| FR-010 | Write nodes that refer to each other | Services that depend on each other | `test_nodes_that_refer_to_each_other_are_written_in_two_steps`, `test_a_node_whose_identifier_is_a_node_of_a_loop_is_written`, `test_a_refused_peer_does_not_clear_the_field_of_a_loop` |
| FR-011 | Create the dependent items of one device in one request at a time | ServiceNow documentation on identification of dependent items | `test_interfaces_of_one_device_are_never_in_two_requests_at_a_time` |
| FR-012 | Add links, and remove them only when the config asks for it | User story 3 | `test_links_are_added_and_not_removed_by_default`, `test_links_are_removed_when_the_config_says_so`, `test_a_link_of_another_type_is_neither_counted_nor_removed` |
| FR-013 | Keep, retire or delete the records whose node is gone, only those with an ID of this sync, and at most `limit` | User story 3 | `test_a_record_whose_node_is_gone_stays_by_default`, `test_only_records_of_the_sync_are_retired_or_deleted`, `test_too_many_gone_nodes_stop_the_sync_before_any_write`, `test_two_infrahubs_do_not_take_each_other_for_a_deleted_node` |
| FR-014 | Compute fields with `values` and `columns` | Choice fields and classes hold codes | `test_columns_are_computed_from_the_node`, `test_the_filters_give_what_servicenow_stores` |
| FR-015 | Refuse a config that cannot work before the first request | Repository rules | `test_a_config_that_cannot_work_is_refused`, `test_a_mapping_that_cannot_be_written_is_refused`, `test_the_cmdb_api_needs_a_discovery_source`, `test_a_source_refuses_the_options_of_a_destination` |
| FR-016 | Send no write during `diff` | Repository rules | `test_a_diff_writes_nothing` |
| FR-017 | Write every kind of the published example, and give an empty diff after it | Repository rules | `test_the_example_writes_every_kind_and_the_second_diff_is_empty` in `test_servicenow_destination_example.py` |
| FR-018 | Stop when the account cannot read a field that finds records, or rows of a table that the Table API writes | A record that the sync does not find is created again | `test_a_record_without_a_readable_identifier_stops_the_sync`, `test_link_rows_that_the_account_cannot_read_stop_the_sync` |
| FR-019 | Delete a new record that `query` leaves out or whose identifiers are stored in another form, and report it | The next sync would create it again | `test_a_record_that_the_query_leaves_out_is_not_created_again_and_again`, `test_a_cut_identifier_does_not_create_one_more_record_on_each_run` |
| FR-020 | Never replace the ID of another system in `id_field` | User story 3 | `test_the_id_of_another_system_is_not_replaced` |
| FR-021 | With `--parallel`, check every tier before the first write, and report failures and remove records after the last | The engine compares and writes one tier at a time | `test_a_sync_in_tiers_finds_the_problems_of_every_tier_before_any_write`, `test_a_sync_in_tiers_writes_the_later_tiers_after_a_failure` |
| FR-022 | Give a moved configuration item its new owner, and remove the relationship to the former one | Live run: ServiceNow kept the relationship to each former device | `test_a_port_that_moves_to_another_device_leaves_the_first_one`, `test_a_move_that_stopped_halfway_is_completed_by_the_next_sync`, `test_the_former_owner_stays_when_servicenow_does_not_create_the_new_relationship`, `test_the_relationship_to_an_owner_that_the_sync_does_not_know_stays`, `test_an_owner_that_is_a_link_is_replaced_too` |
| FR-023 | Never clear a field or remove a link because Infrahub could not load the peer | User story 3 | `test_a_source_that_leaves_peers_out_is_refused`, `test_a_peer_that_infrahub_could_not_name_is_not_a_removed_peer`, `test_nodes_from_a_snapshot_need_complete_peers` |
| FR-024 | Keep a record whose node is gone while the record of another node refers to it | ServiceNow deletes the interfaces of a deleted device | `test_a_device_is_not_deleted_while_a_port_of_infrahub_still_belongs_to_it` |

## Decisions

- **The adapter compares what ServiceNow stores.** It converts each Infrahub value to the text of the ServiceNow field, and compares
  the texts. Converting in the other direction would need a rule for each field to get the Infrahub value back.
- **No deletion by default.** Deleting a device also deletes its interfaces in ServiceNow, and a record can be used by change
  requests that Infrahub does not know.
- **A dry run before each new configuration item.** The identification rules can match a record that the diff did not show, such as
  one with the same serial number. Without the dry run the sync would change this record.
- **`id_field` is optional.** `cmdb_ci` has `correlation_id`, but `cmn_location` does not, and another integration can use it.
- **The code that writes does not depend on DiffSync.** `servicenow_writer.py` takes records and returns results, so another
  version of infrahub-sync can use it.
