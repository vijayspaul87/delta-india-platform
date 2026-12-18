"""Jarvis, the platform's operator (docs/JARVIS.md, PLAN.md §4.13).

triggers.py decides which events deserve a thought (rules, no AI); engine.py works a thought
in rounds of Claude + tools with budgets and checkpoints; tools.py is the tier table of what
it may do (read / safe: never an order, never more risk).
"""
