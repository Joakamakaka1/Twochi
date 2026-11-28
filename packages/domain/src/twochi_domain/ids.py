"""Identifiers of the domain's entities, distinct types over UUID."""

from typing import NewType
from uuid import UUID

CoupleId = NewType("CoupleId", UUID)
PetId = NewType("PetId", UUID)
TraitId = NewType("TraitId", UUID)
UserId = NewType("UserId", UUID)
ConversationId = NewType("ConversationId", UUID)
PersonaVersionId = NewType("PersonaVersionId", UUID)
