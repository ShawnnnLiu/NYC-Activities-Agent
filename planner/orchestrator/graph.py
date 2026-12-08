from langgraph.graph import END, START, StateGraph

from planner.orchestrator.nodes.answer_question import answer_question
from planner.orchestrator.nodes.explain import explain
from planner.orchestrator.nodes.fill_constraints import (
    after_constraints,
    fill_constraints,
)
from planner.orchestrator.nodes.input_check import (
    crisis_support,
    emergency_support,
    greet,
    input_check,
    refuse,
    route,
)
from planner.orchestrator.nodes.retrieve_and_price import (
    after_retrieve,
    next_step,
    retrieve_and_price,
)
from planner.orchestrator.nodes.rewrite_request import after_rewrite, rewrite_request
from planner.orchestrator.nodes.schedule_and_validate import (
    allocate_budget,
    schedule_and_validate,
)
from planner.orchestrator.nodes.select_into_slots import select_into_slots
from planner.orchestrator.state import Services, TurnState


def build_graph():
    graph = StateGraph(TurnState, context_schema=Services)
    graph.add_node("input_check", input_check)
    graph.add_node("refuse", refuse)
    graph.add_node("emergency_support", emergency_support)
    graph.add_node("crisis_support", crisis_support)
    graph.add_node("greet", greet)
    graph.add_node("rewrite_request", rewrite_request)
    graph.add_node("answer_question", answer_question)
    graph.add_node("fill_constraints", fill_constraints)
    graph.add_node("retrieve_and_price", retrieve_and_price)
    graph.add_node("select_into_slots", select_into_slots)
    graph.add_node("schedule_and_validate", schedule_and_validate)
    graph.add_node("allocate_budget", allocate_budget)
    graph.add_node("explain", explain)

    graph.add_edge(START, "input_check")
    graph.add_conditional_edges("input_check", route, {
        "done": END,
        "refuse": "refuse",
        "emergency_support": "emergency_support",
        "crisis_support": "crisis_support",
        "greet": "greet",
        "rewrite_request": "rewrite_request",
    })
    graph.add_conditional_edges("rewrite_request", after_rewrite, {
        "answer_question": "answer_question",
        "fill_constraints": "fill_constraints",
    })
    graph.add_edge("refuse", END)
    graph.add_edge("emergency_support", END)
    graph.add_edge("crisis_support", END)
    graph.add_edge("greet", END)
    graph.add_edge("answer_question", END)
    graph.add_conditional_edges("fill_constraints", after_constraints, {
        "done": END,
        "retrieve_and_price": "retrieve_and_price",
        "explain": "explain",
    })
    graph.add_conditional_edges("retrieve_and_price", after_retrieve, {
        "select_into_slots": "select_into_slots",
        "retrieve_and_price": "retrieve_and_price",
        "allocate_budget": "allocate_budget",
    })
    graph.add_edge("select_into_slots", "schedule_and_validate")
    graph.add_conditional_edges("schedule_and_validate", next_step, {
        "retrieve_and_price": "retrieve_and_price",
        "allocate_budget": "allocate_budget",
    })
    graph.add_edge("allocate_budget", "explain")
    graph.add_edge("explain", END)
    return graph.compile()


TURN_GRAPH = build_graph()
