"""SD-11: connector registry.

AC: "Adding a stub connector needs no change outside the connector's own
code." A connector module registers itself with `@register_connector` at
class-definition time; nothing here or in the router needs editing when a
new tool is added — only the new connector's own file, which decorates
itself.
"""
from __future__ import annotations

from typing import Dict, Type

from app.connectors.base import BaseConnector

#: tool name -> connector class
CONNECTOR_REGISTRY: Dict[str, Type[BaseConnector]] = {}


def register_connector(connector_cls: Type[BaseConnector]) -> Type[BaseConnector]:
    """Class decorator: register a BaseConnector subclass by its `tool` name."""
    if not connector_cls.tool:
        raise ValueError(f"{connector_cls.__name__} must set a non-empty `tool` name")
    CONNECTOR_REGISTRY[connector_cls.tool] = connector_cls
    return connector_cls
