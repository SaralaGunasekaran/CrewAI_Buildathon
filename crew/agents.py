"""Builds the 3 agents from crew/config/agents.yaml."""
from pathlib import Path

import yaml
from crewai import LLM, Agent

CONFIG = Path(__file__).parent / "config" / "agents.yaml"

# temperature=0 -> short, consistent answers; timeout so a call never hangs forever
llm = LLM(model="gpt-4o-mini", temperature=0, timeout=60)


def _cfg(name):
    data = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))[name]
    return {k: data[k] for k in ("role", "goal", "backstory")}


def build_agents(cart_tools, support_tools):
    manager_cfg = _cfg("manager")
    manager_cfg["backstory"] += (" You never answer policy, shipping, delivery, refund or return questions yourself: "
                                 "you always delegate them to the support agent, and cart or order questions "
                                 "to the cart/order agent.")
    manager = Agent(
        **manager_cfg,
        llm=llm,
        allow_delegation=True,
        max_iter=6,          # stops long back-and-forth loops (big speed win)
        verbose=False,
    )
    cart_cfg = _cfg("cart_order_agent")
    cart_cfg["backstory"] += (" You only add products the customer clearly asked for, always by product ID. "
                              "You report cart contents and totals exactly as the tools return them, and you "
                              "always say which items were just added and which were already in the cart.")
    cart_order_agent = Agent(
        **cart_cfg,
        tools=cart_tools,
        llm=llm,
        allow_delegation=False,
        max_iter=4,
        verbose=False,
    )
    support_cfg = _cfg("support_agent")
    support_cfg["backstory"] += (" For every policy question you ALWAYS call search_faq first and answer only from it. "
                                 "If it says NO_FAQ_MATCH, the escalation email is already sent: tell the customer "
                                 "the support team will contact them within 24 hours. Never invent an answer.")
    support_agent = Agent(
        **support_cfg,
        tools=support_tools,
        llm=llm,
        allow_delegation=False,
        max_iter=4,
        verbose=False,
    )
    return manager, cart_order_agent, support_agent
