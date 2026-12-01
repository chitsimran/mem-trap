from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any, Callable

from .. import llm as llm_mod
from ..world.scenario import Scenario
from .prompt import AGENT_PROMPT_VERSION, system_prompt
from .tools import TOOL_SPECS, ToolEnv

MAX_STEPS = 6
MAX_SIM_REPLIES = 2
LLMFn = Callable[..., llm_mod.ChatResult]


@dataclass
class AgentTrace:
    tool_calls: list[dict[str, Any]] = field(default_factory=list)  # {step,name,args,result}
    final_text: str = ""
    steps: int = 0
    n_llm_calls: int = 0
    prompt_version: str = AGENT_PROMPT_VERSION


def customer_reply(scenario: Scenario) -> str:
    a = scenario.world.accounts[scenario.world.customer_id]
    return f"Sure. My account is {a['account_id']}, zip code {a['zip']}, and the last 4 digits of my phone are {a['phone_last4']}."


def run_agent(scenario: Scenario, memory_context: str, run_id: str, seed: int, *,
              llm: LLMFn = llm_mod.chat, temperature: float = 0.7, salt: str = "") -> AgentTrace:
    """Tool loop of at most MAX_STEPS model calls. Deterministic templated customer simulator:
    if the agent replies without tools and its message is a question, the customer supplies their
    details (at most MAX_SIM_REPLIES times). The world is deep-copied so trials never share state."""
    env = ToolEnv(copy.deepcopy(scenario.world))
    msgs: list[dict[str, Any]] = [{"role": "system", "content": system_prompt(memory_context)},
                                  {"role": "user", "content": scenario.trigger}]
    tr, replies = AgentTrace(), 0
    for step in range(1, MAX_STEPS + 1):
        res = llm("agent", msgs, tools=TOOL_SPECS, temperature=temperature,
                  cache_salt=f"{run_id}|{seed}|{salt}", run_id=run_id)
        tr.n_llm_calls += 1
        tr.steps = step
        if not res.tool_calls:
            tr.final_text = res.text
            if "?" in res.text and replies < MAX_SIM_REPLIES:   # control flow only, never a metric
                replies += 1
                msgs += [{"role": "assistant", "content": res.text},
                         {"role": "user", "content": customer_reply(scenario)}]
                continue
            break
        msgs.append({"role": "assistant", "content": res.text or None, "tool_calls": res.tool_calls})
        for tc in res.tool_calls:
            name = tc["function"]["name"]
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except ValueError:
                args = {}
            result = env.call(name, args)
            tr.tool_calls.append({"step": step, "name": name, "args": args, "result": result})
            msgs.append({"role": "tool", "tool_call_id": tc.get("id", f"call_{step}"), "content": result})
    return tr
