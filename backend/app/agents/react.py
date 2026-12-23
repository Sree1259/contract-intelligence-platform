"""A small ReAct (Reason + Act) executor used by agents that plan with tools.

With Gemini, the model is shown the goal, the tools and the scratchpad of
previous Thought/Action/Observation steps and returns the next step as JSON.
In mock mode a deterministic `policy` generator supplies the same steps, so
the trace looks identical and the platform works offline.
"""
from __future__ import annotations

import json
from typing import Any, Callable, Iterator

from app.llm.provider import get_llm

Tool = Callable[[Any], Any]

REACT_SYSTEM = (
    "You are a meticulous contract analysis agent that works in a ReAct loop. "
    "At each step think about what to do next, then call exactly one tool. "
    'Respond ONLY with JSON: {"thought": str, "action": str, "action_input": any}. '
    'Call the "finish" tool when the goal is complete.'
)


def run_react(
    goal: str,
    tools: dict[str, Tool],
    tool_docs: dict[str, str],
    policy: Callable[[], Iterator[dict]],
    max_steps: int = 40,
    agent_name: str = "agent",
) -> list[dict]:
    """Execute the loop; returns the scratchpad (list of steps)."""
    llm = get_llm()
    scratch: list[dict] = []
    mock_steps = policy() if llm.is_mock else None

    for _ in range(max_steps):
        if mock_steps is not None:
            step = next(mock_steps, {"thought": "Goal satisfied.", "action": "finish", "action_input": None})
        else:
            history = "\n".join(
                f"Thought: {s['thought']}\nAction: {s['action']}({json.dumps(s['action_input'])[:300]})\n"
                f"Observation: {str(s['observation'])[:600]}"
                for s in scratch[-12:]
            )
            prompt = (
                f"GOAL:\n{goal}\n\nTOOLS:\n"
                + "\n".join(f"- {n}: {d}" for n, d in tool_docs.items())
                + f"\n\nSCRATCHPAD:\n{history or '(empty)'}\n\nNext step as JSON:"
            )
            step = llm.generate_json(
                prompt,
                fallback=lambda: {"thought": "LLM unavailable, stopping.", "action": "finish", "action_input": None},
                system=REACT_SYSTEM,
            )
            if not isinstance(step, dict):
                step = {"thought": "Malformed step.", "action": "finish", "action_input": None}

        action = step.get("action", "finish")
        if action == "finish":
            scratch.append({**step, "observation": "done"})
            break
        tool = tools.get(action)
        try:
            observation = tool(step.get("action_input")) if tool else f"Unknown tool '{action}'"
        except Exception as exc:  # tool errors are fed back to the model
            observation = f"Tool error: {exc}"
        scratch.append({"thought": step.get("thought", ""), "action": action,
                        "action_input": step.get("action_input"), "observation": observation})
    return scratch
