"""
Engine registry: which engine class plays each game family (poker_engine/state_contract.py FAMILIES).

A room stored in the database names its variant; Variant.family says the family and engine_for() gives the class
that builds the table (app.table_from_db_row goes through here, never through a hard-coded class). Only the
Hold'em family has an engine today; a Stud or Draw engine registers itself with register() and must take the same
constructor arguments and emit the same client state (state_contract.validate_state).
"""

from typing import Dict, Type

from .state_contract import FAMILIES, FAMILY_HOLDEM
from .table import Table

_ENGINES: Dict[str, Type] = {FAMILY_HOLDEM: Table}


def register(family: str, engine_cls: Type) -> None:
    if family not in FAMILIES:
        raise ValueError(f'unknown family {family!r}; known: {FAMILIES}')
    _ENGINES[family] = engine_cls


def engine_class(family: str) -> Type:
    if family not in FAMILIES:
        raise ValueError(f'unknown family {family!r}; known: {FAMILIES}')
    try:
        return _ENGINES[family]
    except KeyError:
        raise NotImplementedError(f'no engine registered for the {family} family yet')


def engine_for(variant) -> Type:
    """The engine class that plays this variant."""
    return engine_class(variant.family)
