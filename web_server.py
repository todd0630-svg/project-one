import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from signal_noise.agents import DummyAgent, HumanAgent
from signal_noise.engine import GameState


STATIC_DIR = Path(__file__).parent / "web" / "static"
current_game = None
human_agent = None


def create_game():
    global current_game, human_agent

    def agent_factory(name, faction):
        if name == "AI_1":
            human = HumanAgent(name=name, faction=faction)
            human.credits = 8
            return human
        return DummyAgent(name=name, faction=faction)

    current_game = GameState(seed=2026, agent_factory=agent_factory)
    human_agent = current_game.agents["AI_1"]
    return current_game


create_game()


def snapshot():
    obs = human_agent.build_observation(current_game)
    result = {
        "observation": obs,
        "round": current_game.round_num,
        "finished": current_game.round_num > 8,
        "event_log": current_game.event_log[-12:],
    }
    if current_game.round_num > 8:
        metrics = current_game.score_and_finish()
        result["metrics"] = {
            "scores": metrics.scores,
            "winners": metrics.winners,
            "tie": metrics.tie_winners,
        }
    return result


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/state":
            self.send_json(200, snapshot())
            return

        if path == "/" or path == "":
            path = "/index.html"
        file_path = (STATIC_DIR / path.lstrip("/")).resolve()
        if STATIC_DIR.resolve() not in file_path.parents and file_path != (STATIC_DIR.resolve() / "index.html"):
            self.send_response(404)
            self.end_headers()
            return
        if not file_path.is_file():
            self.send_response(404)
            self.end_headers()
            return

        content = file_path.read_bytes()
        content_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Invalid JSON"})
            return

        if path == "/api/reset":
            create_game()
            self.send_json(200, snapshot())
            return

        if path == "/api/turn":
            if current_game.round_num > 8:
                self.send_json(409, {"error": "Match has finished"})
                return
            claims = payload.get("claims", [])
            orders = payload.get("orders", {})
            human_agent.submit_turn(claims, orders)
            try:
                current_game.run_round()
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
                return
            self.send_json(200, snapshot())
            return

        self.send_json(404, {"error": "Unknown endpoint"})

    def log_message(self, format, *args):
        return


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 8000), Handler)
    print("SIGNAL / NOISE prototype: http://127.0.0.1:8000")
    server.serve_forever()


if __name__ == "__main__":
    main()
