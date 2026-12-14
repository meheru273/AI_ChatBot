"""The harness and each middleware, driven by scripted models (no LLM calls)."""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from app.harness import (
    Compaction,
    Filesystem,
    Offloading,
    Planning,
    Skills,
    SubAgent,
    Subagents,
    build_harness,
)
from app.harness.graph import OUT_OF_BUDGET


def call(name: str, args: dict | None = None, id: str = "c1") -> AIMessage:
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": args or {}, "id": id}]
    )


def answer(text: str = "done", tokens: int = 0) -> AIMessage:
    usage = {"input_tokens": tokens, "output_tokens": 0, "total_tokens": tokens}
    return AIMessage(content=text, usage_metadata=usage)


class Scripted:
    """Plays back responses in order; records what each call was bound to and sent."""

    def __init__(self, *responses: AIMessage) -> None:
        self.responses = list(responses)
        self.bound: list[list[str]] = []
        self.sent: list[list] = []

    def bind_tools(self, tools):
        self.bound.append([t.name for t in tools])
        return self

    async def ainvoke(self, messages):
        self.sent.append(list(messages))
        return self.responses.pop(0)


async def run(graph, text: str = "go") -> dict:
    return await graph.ainvoke({"messages": [HumanMessage(text)]})


def system_prompt(model: Scripted, call_index: int) -> str:
    return model.sent[call_index][0].content


async def test_the_plan_is_shown_in_every_later_prompt():
    todos = [{"content": "read sales", "status": "done"}, {"content": "write report"}]
    model = Scripted(call("write_todos", {"todos": todos}), answer())
    graph = build_harness(model=model, prompt="base", middleware=[Planning()])

    state = await run(graph)

    assert state["todos"][1] == {"content": "write report", "status": "pending"}
    assert "[x] read sales" in system_prompt(model, 1)
    assert "[ ] write report" in system_prompt(model, 1)


async def test_files_written_can_be_read_and_edited():
    model = Scripted(
        call("write_file", {"path": "/n.md", "content": "Hayes: 112 orders"}, "c1"),
        call("edit_file", {"path": "/n.md", "old": "112", "new": "113"}, "c2"),
        call("read_file", {"path": "/n.md"}, "c3"),
        answer(),
    )
    graph = build_harness(model=model, prompt="base", middleware=[Filesystem()])

    state = await run(graph)

    assert state["files"] == {"/n.md": "Hayes: 113 orders"}
    assert state["messages"][-2].content == "Hayes: 113 orders"
    assert "/n.md" in system_prompt(model, 3)


async def test_a_big_tool_result_is_offloaded_to_a_file():
    @tool
    def big_report() -> str:
        """Returns a long report."""
        return "\n".join(f"row {i}: 123 orders, £4,560.00" for i in range(600))

    model = Scripted(call("big_report"), answer())
    graph = build_harness(
        model=model,
        prompt="base",
        tools=[big_report],
        middleware=[Filesystem(), Offloading(limit=500)],
    )

    state = await run(graph)

    result = next(m for m in state["messages"] if isinstance(m, ToolMessage))
    assert "/tool_results/c1.txt" in result.content
    assert len(result.content) < 1000
    assert state["files"]["/tool_results/c1.txt"].count("\n") == 599
    # The model's next call saw the preview, not the 600 rows.
    assert "row 599" not in str(model.sent[1])


async def test_compaction_summarises_old_messages_and_keeps_tool_pairs_whole():
    @tool
    def lookup() -> str:
        """Looks something up."""
        return "x " * 400

    # Every summary is the same; compaction may run more than once as results grow.
    summariser = Scripted(*[answer("SUMMARY: Hayes sold 112 orders on Friday.")] * 5)
    model = Scripted(
        call("lookup", id="c1"),
        call("lookup", id="c2"),
        call("lookup", id="c3"),
        answer(),
    )
    graph = build_harness(
        model=model,
        prompt="base",
        tools=[lookup],
        middleware=[Compaction(summariser, trigger=600, keep=3)],
    )

    state = await run(graph)

    assert state["summary"].startswith("SUMMARY")
    assert "SUMMARY" in system_prompt(model, 3)
    assert len(state["messages"]) < 8
    first_kept = state["messages"][0]
    assert not isinstance(first_kept, ToolMessage)  # never an orphaned result


async def test_a_subagent_returns_only_its_answer_and_its_tokens_count():
    @tool
    def sales() -> str:
        """Sales figures."""
        return "DETAILED ROWS " * 50

    sub_model = Scripted(
        call("sales", id="s1"), answer("Hayes was 46% below West Drayton.", 900)
    )
    analyst = SubAgent("analyst", "figures", "You analyse.", (sales,))
    model = Scripted(
        call("task", {"agent": "analyst", "task": "Compare Friday sales"}),
        answer(tokens=100),
    )
    graph = build_harness(
        model=model, prompt="base", middleware=[Subagents(sub_model, [analyst])]
    )

    state = await run(graph)

    result = next(m for m in state["messages"] if isinstance(m, ToolMessage))
    assert result.content == "Hayes was 46% below West Drayton."
    assert "DETAILED ROWS" not in str(model.sent[1])  # isolation
    assert state["tokens_used"] == 1000  # parent 100 + subagent 900
    assert sub_model.sent[0][-1].content == "Compare Friday sales"  # brief only


async def test_a_spent_budget_forces_an_answer_without_tools():
    @tool
    def lookup() -> str:
        """Looks something up."""
        return "fact"

    model = Scripted(
        AIMessage(
            content="",
            tool_calls=[{"name": "lookup", "args": {}, "id": "c1"}],
            usage_metadata={
                "input_tokens": 5000,
                "output_tokens": 0,
                "total_tokens": 5000,
            },
        ),
        answer("partial answer"),
    )
    graph = build_harness(model=model, prompt="base", tools=[lookup], token_budget=4000)

    state = await run(graph)

    assert model.bound[1] == []
    assert model.sent[1][-1].content == OUT_OF_BUDGET
    assert state["messages"][-1].content == "partial answer"


async def test_skills_are_listed_and_loadable():
    model = Scripted(call("read_skill", {"name": "reorder-stock"}), answer())
    graph = build_harness(model=model, prompt="base", middleware=[Skills()])

    state = await run(graph)

    assert "reorder-stock" in system_prompt(model, 0)
    assert "par plus one" in state["messages"][-2].content
