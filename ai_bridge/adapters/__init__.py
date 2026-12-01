"""Adapter SDK: contratos formais entre o AI Bridge e CLIs de agente.

Regra central: um adapter **descreve** como lançar um agente de forma segura;
ele nunca executa nada por conta própria. Quem executa é o runtime, sob gate.
"""
from .contract import SCHEMA, LaunchPlan, Resolution, capabilities
from . import execution
from .wrappers import resolve_launch

__all__ = ['SCHEMA', 'LaunchPlan', 'Resolution', 'capabilities',
           'resolve_launch', 'execution']
