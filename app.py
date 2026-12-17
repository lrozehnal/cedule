import argparse
import hmac
import html
import re
import secrets
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


STATUSES = ("To do", "In progress", "Done")
MAX_BODY = 16384


def connect(path):
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize(path):
    with closing(connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS boards (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY,
                board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                status TEXT NOT NULL
            );
        """)


def escape(value):
    return html.escape(str(value), quote=True)


class KanbanServer(ThreadingHTTPServer):
    def __init__(self, address, database):
        initialize(database)
        super().__init__(address, KanbanHandler)
        self.database = database
        self.token = secrets.token_urlsafe(32)


class KanbanHandler(BaseHTTPRequestHandler):
    def send_page(self, content, status=200):
        page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Cedule</title><style>
body {{ font: 16px system-ui, sans-serif; max-width: 1100px; margin: 2rem auto; padding: 0 1rem; }}
form {{ margin: .5rem 0; }} input {{ padding: .4rem; }} button {{ padding: .4rem; cursor: pointer; }}
.columns {{ display: flex; gap: 1rem; flex-wrap: wrap; }}
section {{ background: #f2f2f2; padding: 1rem; flex: 1 1 220px; }}
article {{ background: white; padding: .75rem; margin: .5rem 0; overflow-wrap: anywhere; }}
</style></head><body><h1><a href="/">Cedule</a></h1>{content}</body></html>"""
        body = page.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, path):
        self.send_response(303)
        self.send_header("Location", path)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def token_input(self):
        return f'<input type="hidden" name="token" value="{escape(self.server.token)}">'

    def do_GET(self):
        path = urlsplit(self.path).path
        with closing(connect(self.server.database)) as db:
            if path == "/":
                boards = db.execute("SELECT id, name FROM boards ORDER BY id").fetchall()
                links = "".join(f'<li><a href="/boards/{board_id}">{escape(name)}</a></li>' for board_id, name in boards)
                self.send_page(f"""<h2>Boards</h2><ul>{links}</ul>
<form method="post" action="/boards">{self.token_input()}
<label>Board name <input name="name" maxlength="200" required></label>
<button>Create board</button></form>""")
                return

            match = re.fullmatch(r"/boards/([0-9]{1,18})", path)
            if not match:
                self.send_page("Not found", 404)
                return
            board_id = int(match.group(1))
            board = db.execute("SELECT name FROM boards WHERE id = ?", (board_id,)).fetchone()
            if board is None:
                self.send_page("Board not found", 404)
                return
            tasks = db.execute("SELECT id, title, status FROM tasks WHERE board_id = ? ORDER BY id", (board_id,)).fetchall()

        columns = []
        for index, status in enumerate(STATUSES):
            cards = []
            for task_id, title, task_status in tasks:
                if task_status != status:
                    continue
                buttons = ""
                if index > 0:
                    buttons += f'<button name="status" value="{escape(STATUSES[index - 1])}">← {escape(STATUSES[index - 1])}</button>'
                if index < len(STATUSES) - 1:
                    buttons += f'<button name="status" value="{escape(STATUSES[index + 1])}">{escape(STATUSES[index + 1])} →</button>'
                cards.append(f"""<article><div>{escape(title)}</div>
<form method="post" action="/boards/{board_id}/tasks/{task_id}/move">{self.token_input()}{buttons}</form>
<form method="post" action="/boards/{board_id}/tasks/{task_id}/delete">{self.token_input()}<button>Delete</button></form></article>""")
            columns.append(f"<section><h3>{escape(status)}</h3>{''.join(cards)}</section>")
        self.send_page(f"""<p><a href="/">All boards</a></p><h2>{escape(board[0])}</h2>
<form method="post" action="/boards/{board_id}/tasks">{self.token_input()}
<label>Task title <input name="title" maxlength="200" required></label>
<button>Add task</button></form><div class="columns">{''.join(columns)}</div>""")

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.send_page("Invalid request", 400)
            return
        if length < 0 or length > MAX_BODY or self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self.send_page("Invalid request", 400)
            return
        try:
            form = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True, max_num_fields=20)
        except (UnicodeDecodeError, ValueError):
            self.send_page("Invalid request", 400)
            return
        if not hmac.compare_digest(form.get("token", [""])[0].encode("utf-8"), self.server.token.encode("ascii")):
            self.send_page("Invalid request", 403)
            return

        path = urlsplit(self.path).path
        with closing(connect(self.server.database)) as db, db:
            if path == "/boards":
                name = form.get("name", [""])[0].strip()
                if not name or len(name) > 200:
                    self.send_page("Invalid board name", 400)
                    return
                board_id = db.execute("INSERT INTO boards (name) VALUES (?)", (name,)).lastrowid
                destination = f"/boards/{board_id}"
            else:
                match = re.fullmatch(r"/boards/([0-9]{1,18})/tasks(?:/([0-9]{1,18})/(move|delete))?", path)
                if not match:
                    self.send_page("Not found", 404)
                    return
                board_id = int(match.group(1))
                task_id = int(match.group(2)) if match.group(2) else None
                action = match.group(3)
                if db.execute("SELECT 1 FROM boards WHERE id = ?", (board_id,)).fetchone() is None:
                    self.send_page("Board not found", 404)
                    return
                if action is None:
                    title = form.get("title", [""])[0].strip()
                    if not title or len(title) > 200:
                        self.send_page("Invalid task title", 400)
                        return
                    db.execute("INSERT INTO tasks (board_id, title, status) VALUES (?, ?, ?)", (board_id, title, STATUSES[0]))
                elif action == "move":
                    status = form.get("status", [""])[0]
                    if status not in STATUSES:
                        self.send_page("Invalid status", 400)
                        return
                    result = db.execute("UPDATE tasks SET status = ? WHERE id = ? AND board_id = ?", (status, task_id, board_id))
                    if result.rowcount == 0:
                        self.send_page("Task not found", 404)
                        return
                else:
                    result = db.execute("DELETE FROM tasks WHERE id = ? AND board_id = ?", (task_id, board_id))
                    if result.rowcount == 0:
                        self.send_page("Task not found", 404)
                        return
                destination = f"/boards/{board_id}"
        self.redirect(destination)


def main():
    parser = argparse.ArgumentParser(description="Run the local Cedule kanban server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--database", default="cedule.db")
    args = parser.parse_args()
    with KanbanServer((args.host, args.port), args.database) as server:
        print(f"Serving on http://{args.host}:{server.server_port} (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
