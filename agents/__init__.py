from __future__ import annotations

__all__ = [
    "create_supervisor_graph",
    "IntentRouterAgent",
    "KnowledgeRAGAgent",
    "TicketHandlerAgent",
    "ComplianceCheckerAgent",
    "LogisticsHandlerAgent",
    "SupportDiagnosisAgent",
]


def __getattr__(name: str):
    if name == "create_supervisor_graph":
        from agents.supervisor import create_supervisor_graph
        return create_supervisor_graph
    if name == "IntentRouterAgent":
        from agents.intent_router import IntentRouterAgent
        return IntentRouterAgent
    if name == "KnowledgeRAGAgent":
        from agents.knowledge_rag import KnowledgeRAGAgent
        return KnowledgeRAGAgent
    if name == "TicketHandlerAgent":
        from agents.ticket_handler import TicketHandlerAgent
        return TicketHandlerAgent
    if name == "ComplianceCheckerAgent":
        from agents.compliance_checker import ComplianceCheckerAgent
        return ComplianceCheckerAgent
    if name == "LogisticsHandlerAgent":
        from agents.logistics_handler import LogisticsHandlerAgent
        return LogisticsHandlerAgent
    if name == "SupportDiagnosisAgent":
        from agents.support_diagnosis import SupportDiagnosisAgent
        return SupportDiagnosisAgent
    raise AttributeError(name)
