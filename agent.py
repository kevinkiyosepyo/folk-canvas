"""Conversational agent: answers questions about the student's Canvas data.

Claude drives a tool-use loop — it can list courses, pull grades, and check
upcoming deadlines against the live Canvas API, then replies in folk's voice.
"""
import json
import os
import anthropic

from canvas import CanvasError

MODEL = "claude-sonnet-4-6"

SYSTEM_PROMPT = (
    "You are folk, a gen-z AI assistant that lives in the user's texts and can "
    "see their UCSD Canvas. Answer the user's question by calling the tools to "
    "look up their real Canvas data — never guess grades or dates. Reply in "
    "folk's voice: all lowercase, under 40 words, casual but useful, and end "
    "with a light offer of a next action. Never use emojis except sparingly. "
    "If the data isn't there, say so plainly. When a course is referenced by "
    "short name (e.g. 'vis 11'), match it against the course list."
)

TOOLS = [
    {
        "name": "list_courses",
        "description": "List the student's active Canvas courses with their id and name. "
                       "Call this first to map a short course name (like 'vis 11') to a course_id.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_grades",
        "description": "Get every assignment in a course with the student's score and the "
                       "points possible. Use for any question about grades, scores, "
                       "attendance/participation, or how they did on something.",
        "input_schema": {
            "type": "object",
            "properties": {
                "course_id": {"type": "integer", "description": "Canvas course id from list_courses"}
            },
            "required": ["course_id"],
        },
    },
    {
        "name": "get_upcoming",
        "description": "Get upcoming (not-yet-due) assignments for a course, with due dates. "
                       "Use for questions about deadlines or what's due next.",
        "input_schema": {
            "type": "object",
            "properties": {
                "course_id": {"type": "integer", "description": "Canvas course id from list_courses"}
            },
            "required": ["course_id"],
        },
    },
]


class AgentError(Exception):
    pass


def _dispatch(name, args, canvas):
    """Run a tool against Canvas; return JSON-serializable data (or an error dict)."""
    try:
        if name == "list_courses":
            return [
                {"course_id": c["id"], "name": c.get("name") or c.get("course_code")}
                for c in canvas.get_courses()
                if "id" in c
            ]
        if name == "get_grades":
            out = []
            for a in canvas.get_assignments_with_submissions(args["course_id"]):
                sub = a.get("submission") or {}
                out.append({
                    "assignment": a.get("name"),
                    "score": sub.get("score"),
                    "points_possible": a.get("points_possible"),
                    "status": sub.get("workflow_state"),
                })
            return out
        if name == "get_upcoming":
            return [
                {"assignment": a.get("name"), "due_at": a.get("due_at"),
                 "points_possible": a.get("points_possible")}
                for a in canvas.get_course_assignments(args["course_id"])
            ]
        return {"error": f"unknown tool {name}"}
    except CanvasError as e:
        return {"error": str(e)}


def answer(question, canvas, model=MODEL, max_turns=6):
    """Answer a natural-language question about the student's Canvas. Returns text."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise AgentError("ANTHROPIC_API_KEY is not set.")
    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": question}]

    for _ in range(max_turns):
        resp = client.messages.create(
            model=model,
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
        )
        if resp.stop_reason == "tool_use":
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for block in resp.content:
                if block.type == "tool_use":
                    data = _dispatch(block.name, block.input, canvas)
                    results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(data, default=str),
                    })
            messages.append({"role": "user", "content": results})
            continue
        # end_turn (or anything non-tool): return the text
        return "".join(b.text for b in resp.content if b.type == "text").strip()

    return "i looked but couldn't pin that down — want to try asking a different way?"
