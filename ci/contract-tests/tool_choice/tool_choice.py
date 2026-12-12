"""Section 9.2: does a model pick the right LedgerGate tool? Scored over repeated runs, never judged on one.

Reads the tool list from the running server (signed in, the way any client gets it), gives it with each question
in questions.json to a model served by Ollama, and compares the tool the model calls with the expected one
("expect": null means the right answer is no tool at all). Each question runs --runs times; the score is the
share of all trials that picked the expected tool. Exit status 1 when the score is below --min-score.

  python tool_choice/tool_choice.py --base-url http://localhost:8080 --sign-in --model qwen3:4b --runs 3

--describe NAME="text" replaces one tool's description in the list sent to the model (nothing on the server
changes): a way to try a reworded description before you change the code.
"""

import argparse
import json
import pathlib
import sys
import time

import httpx

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))      # the contract tests' conftest
from conftest import SignIn, rpc  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
SYSTEM = ("You are the assistant in LedgerGate, a bank's app. The signed-in customer is C-1004, with accounts "
          "A-2006 and A-2007. Call a tool when one fits the customer's request. When none fits, answer in words.")


def tool_list(base_url, sign_in, user, password):
    auth = {"auth": SignIn(user, password)} if sign_in else {}
    with httpx.Client(base_url=base_url, timeout=30, **auth) as http:
        reply = rpc(http, "tools/list")
    reply.raise_for_status()
    return reply.json()["result"]["tools"]


def as_functions(tools, describe):
    return [{"type": "function", "function": {"name": t["name"],
             "description": describe.get(t["name"], t.get("description", "")), "parameters": t["inputSchema"]}}
            for t in tools]


def choose(ollama, model, functions, question):
    # The model may write its reasoning before the call (qwen3 does, even with think off): room for that, then a
    # cap, so a long answer in words (no tool chosen) cannot run for minutes.
    body = {"model": model, "stream": False, "think": False, "tools": functions, "options": {"num_predict": 1024},
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}]}
    reply = httpx.post(f"{ollama}/api/chat", json=body, timeout=600)
    reply.raise_for_status()
    calls = reply.json()["message"].get("tool_calls") or []
    return calls[0]["function"]["name"] if calls else None


def model_id(ollama, model):
    for entry in httpx.get(f"{ollama}/api/tags", timeout=30).json()["models"]:
        if entry["name"] == model:
            return entry["digest"][:12]
    raise SystemExit(f"model {model} is not pulled into {ollama}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--sign-in", action="store_true")
    parser.add_argument("--user", default="dara")
    parser.add_argument("--password", default="dara-local-only")
    parser.add_argument("--ollama", default="http://localhost:11434")
    parser.add_argument("--model", default="qwen3:4b")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--min-score", type=float, default=0.0,
                        help="the share of right answers needed to pass; the default 0.0 always passes, "
                             "so the pipeline's threshold (0.85) is what gates")
    parser.add_argument("--questions", default=str(HERE / "questions.json"))
    parser.add_argument("--describe", action="append", default=[], metavar='NAME="text"')
    args = parser.parse_args()

    describe = dict(item.split("=", 1) for item in args.describe)
    questions = json.loads(pathlib.Path(args.questions).read_text(encoding="utf-8"))
    functions = as_functions(tool_list(args.base_url, args.sign_in, args.user, args.password), describe)
    print(f"model {args.model} ({model_id(args.ollama, args.model)}), {len(functions)} tools, "
          f"{len(questions)} questions, {args.runs} runs each")
    for name, text in describe.items():
        print(f"description replaced for this run: {name} = {text!r}")
    started, hits, trials = time.monotonic(), 0, 0
    for item in questions:
        picks = [choose(args.ollama, args.model, functions, item["question"]) for _ in range(args.runs)]
        right = sum(pick == item["expect"] for pick in picks)
        hits, trials = hits + right, trials + len(picks)
        others = sorted({str(p) for p in picks if p != item["expect"]})
        print(f"{right}/{len(picks)}  expect {str(item['expect']):24} {item['question']}"
              + (f"   (also: {', '.join(others)})" if others else ""))
    score = hits / trials
    verdict = "PASS" if score >= args.min_score else "FAIL"
    print(f"score {hits}/{trials} = {score:.2f}, minimum {args.min_score:.2f}: {verdict} "
          f"({time.monotonic() - started:.0f} s)")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
