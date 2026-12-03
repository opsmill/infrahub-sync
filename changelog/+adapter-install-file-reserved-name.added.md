Added the option `--allow-reserved-name` to `infrahub-sync adapters install --file`, and the query parameter `allow_reserved_name` to `POST /api/adapters/install/file`. A site with no network can now install the prebuilt adapter file that an adapter release attaches, under the name of an adapter that the Sync image carries, such as `netbox`. What changes for an administrator:

- Without the option, a prebuilt file under a reserved name is refused with `adapter-name-reserved`, as before. The message now names the option.
- With the option, Sync accepts the file and does not check where it comes from: the administrator takes its origin on trust. The history entry, the event `adapter.installed` and the answer record `reserved_name_override`, and the command prints a warning that names the reserved name.
- `adapters history` shows the source as "file under a reserved name", and `adapters show` and `adapters list` show it in the origin of the active version. An activation of such a version records it too.
- `infrahub` and `genericrestapi` stay refused with the option. A source archive, a project directory and an adapter source do not take the option: the command refuses it with a usage error.
- The option with a name that is not reserved changes nothing.
