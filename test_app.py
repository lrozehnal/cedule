import http.client
import os
import re
import tempfile
import threading
import unittest
from urllib.parse import urlencode

from app import KanbanServer


class KanbanTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database = os.path.join(self.directory.name, "test.db")
        self.start_server()

    def start_server(self):
        self.server = KanbanServer(("127.0.0.1", 0), self.database)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)

    def stop_server(self):
        self.connection.close()
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def tearDown(self):
        self.stop_server()
        self.directory.cleanup()

    def request(self, method, path, data=None):
        body = urlencode(data).encode() if data is not None else None
        headers = {"Content-Type": "application/x-www-form-urlencoded"} if data is not None else {}
        self.connection.request(method, path, body, headers)
        response = self.connection.getresponse()
        content = response.read().decode()
        return response.status, response.getheader("Location"), content

    def post(self, path, **data):
        return self.request("POST", path, {"token": self.server.token, **data})

    def test_boards_tasks_and_persistence(self):
        status, first, _ = self.post("/boards", name="First <board>")
        self.assertEqual(status, 303)
        _, second, _ = self.post("/boards", name="Second")
        self.assertNotEqual(first, second)
        self.assertEqual(self.post(first + "/tasks", title="Task <one>")[0], 303)
        self.assertEqual(self.post(second + "/tasks", title="Other task")[0], 303)

        _, _, page = self.request("GET", first)
        self.assertIn("First &lt;board&gt;", page)
        self.assertIn("Task &lt;one&gt;", page)
        self.assertNotIn("Other task", page)
        task_path = re.search(r'action="(/boards/\d+/tasks/\d+)/move"', page).group(1)
        self.assertEqual(self.post(task_path + "/move", status="In progress")[0], 303)
        _, _, page = self.request("GET", first)
        self.assertLess(page.index("<h3>In progress</h3>"), page.index("Task &lt;one&gt;"))
        self.assertLess(page.index("Task &lt;one&gt;"), page.index("<h3>Done</h3>"))

        self.stop_server()
        self.start_server()
        _, _, page = self.request("GET", first)
        self.assertIn("Task &lt;one&gt;", page)
        self.assertLess(page.index("<h3>In progress</h3>"), page.index("Task &lt;one&gt;"))
        self.assertEqual(self.post(task_path + "/delete")[0], 303)
        self.assertNotIn("Task &lt;one&gt;", self.request("GET", first)[2])
        self.assertIn("Other task", self.request("GET", second)[2])

    def test_validation_and_board_isolation(self):
        _, first, _ = self.post("/boards", name="First")
        _, second, _ = self.post("/boards", name="Second")
        self.assertEqual(self.post(first + "/tasks", title="  ")[0], 400)
        self.assertEqual(self.post(first + "/tasks", title="Task")[0], 303)
        page = self.request("GET", first)[2]
        task_path = re.search(r'action="(/boards/\d+/tasks/\d+)/move"', page).group(1)
        foreign_task = task_path.replace(first, second, 1)
        self.assertEqual(self.post(foreign_task + "/delete")[0], 404)
        self.assertEqual(self.post(task_path + "/move", status="Unknown")[0], 400)
        self.assertEqual(self.request("POST", "/boards", {"name": "No token"})[0], 403)
        self.assertEqual(self.request("POST", "/boards", {"token": "é", "name": "Bad token"})[0], 403)
        self.assertEqual(self.request("GET", "/boards/" + "9" * 100)[0], 404)
        self.assertEqual(self.post("/boards/999/tasks", title="Missing board")[0], 404)
        self.assertIn("Task", self.request("GET", first)[2])


if __name__ == "__main__":
    unittest.main()
