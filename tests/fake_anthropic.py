"""Minimal stand-in for the Anthropic Messages API, used ONLY by the tests.

It checks the request shape the app sends (headers, system prompt, tools, tool_result round-trip) and
answers like the real API would: first a tool_use block, then a final text block. Translation requests
get every value wrapped in «lang» markers so tests can see what was translated.

This verifies the app's integration code, NOT Claude's real behaviour or the live API.
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

CALLS = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.startswith("/serp"):         # stand-in for SerpAPI google_shopping
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(self.path).query)
            CALLS.append({"serp_q": q.get("q", [""])[0], "gl": q.get("gl", [""])[0], "has_key": bool(q.get("api_key"))})
            return self._send(200, {"shopping_results": [
                {"title": "Urea 46% 1kg", "price": "₹299.00", "extracted_price": 299.0, "source": "Amazon.in", "link": "https://example.test/a"},
                {"title": "Urea fertilizer 5kg", "price": "₹189.00", "extracted_price": 189.0, "source": "Flipkart", "link": "https://example.test/f"},
                {"title": "no link item", "price": "₹1", "source": "X"}]})
        self._send(200, CALLS)                    # test hook: inspect what the app sent

    def do_POST(self):
        if self.path.startswith("/serper"):        # stand-in for Serper.dev shopping
            n = int(self.headers.get("Content-Length", 0)); q = json.loads(self.rfile.read(n)).get("q", "")
            if self.headers.get("X-API-KEY") != "serper-test":
                return self._send(403, {"message": "bad key"})
            return self._send(200, {"shopping": [{"title": q + " pack", "source": "BigHaat", "price": "₹1,249", "link": "https://example.test/s", "imageUrl": "https://example.test/i.jpg", "rating": 4.4}]})
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/v1/messages" or not self.headers.get("x-api-key") or not self.headers.get("anthropic-version"):
            return self._send(401, {"error": {"type": "authentication_error", "message": "bad request shape"}})
        CALLS.append({"system": body.get("system", "")[:400], "system_tail": body.get("system", "")[-300:], "tools": [t["name"] for t in body.get("tools", [])], "model": body.get("model"),
                      "n_messages": len(body["messages"]), "last_is_tool_result": isinstance(body["messages"][-1]["content"], list)})
        system, msgs = body.get("system", ""), body["messages"]
        if system.startswith("Translate these short UI labels"):
            lang = system.split(" into ")[1].split(" (")[0]
            src = json.loads(msgs[0]["content"])
            out = {k: f"«{lang}» {v}" for k, v in src.items()}
            return self._send(200, {"content": [{"type": "text", "text": "Here you go:\n" + json.dumps(out, ensure_ascii=False)}], "stop_reason": "end_turn"})
        last = msgs[-1]["content"]
        if isinstance(last, list) and last and last[0].get("type") == "image":
            return self._send(200, {"content": [{"type": "text", "text": '{"crop": "tomato", "label": "potassium_deficiency", "confidence": 0.8, "reason": "brown leaf edges"}'}], "stop_reason": "end_turn"})
        if isinstance(last, list) and last and last[0].get("type") == "tool_result":
            data = json.loads(last[0]["content"])
            top = data[0] if isinstance(data, list) and data else {}
            return self._send(200, {"content": [{"type": "text", "text": f"FAKE-CLAUDE: best {top.get('market')} at Rs {top.get('modal')}"}], "stop_reason": "end_turn"})
        return self._send(200, {"content": [{"type": "text", "text": "Let me check."}, {"type": "tool_use", "id": "toolu_1", "name": "get_market_prices", "input": {"crop": "Tomato"}}], "stop_reason": "tool_use"})


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 5099), Handler).serve_forever()
