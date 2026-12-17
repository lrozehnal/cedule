# Cedule

A simple, local, single-user kanban board. Create separate boards for projects,
add tasks, move them between To do, In progress and Done, and delete them when
they are no longer needed. Boards and tasks persist in SQLite.

## Run

Requires Python 3.8 or newer; no packages need to be installed.

```sh
python3 app.py
```

Open http://127.0.0.1:8000. Stop the server with Ctrl+C. Data is saved in
`cedule.db` in the current directory; back up this file to keep your data.
Use `--database /path/to/cedule.db` to choose another location and `--port`
to change the port. Run `python3 app.py --help` for all options.

The server has no login or multiuser access control. It listens only on
localhost by default; do not expose it to an untrusted network.

## Test

```sh
python3 -m unittest
```
