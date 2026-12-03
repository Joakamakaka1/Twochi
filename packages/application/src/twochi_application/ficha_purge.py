"""What the Ficha's owner deleted is deleted for good thirty days later (TWO-81, ADR
0034), a step of the worker's sweep.

The traits and the style samples deleted more than thirty days ago go, as rows. The text
of a rendered Ficha goes once the next version of the pet's Ficha is thirty days old:
each version holds the sensitive topics and the samples of its day, so it would outlive
the deletion. Its hash, its token count and its number stay, and so do the messages that
cite it. The pet's current Ficha, its last version, is never touched. The thirty days
are the memories' (`purge_cutoff`), and the database's policies say them too.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from twochi_application.actors import SystemActor
from twochi_application.ports import Database
from twochi_domain.memory import purge_cutoff

_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class FichaPurged:
    """How many rows the sweep deleted and how many Fichas it cleared."""

    traits: int
    samples: int
    versions: int


async def purge_ficha(*, db: Database, now: datetime) -> FichaPurged:
    """Delete the traits and the samples deleted more than thirty days before `now` and
    clear the text of the Fichas replaced that long ago. One transaction, repeatable: a
    second run finds nothing left to do."""
    cutoff = purge_cutoff(now)
    async with db.transaction(SystemActor("sweep")) as tx:
        purged = FichaPurged(
            traits=await tx.traits.purge(deleted_before=cutoff),
            samples=await tx.style_samples.purge(deleted_before=cutoff),
            versions=await tx.persona_versions.purge_replaced(
                replaced_before=cutoff, at=now
            ),
        )
    _log.info(
        "ficha purge: traits=%d samples=%d versions=%d",
        purged.traits,
        purged.samples,
        purged.versions,
    )
    return purged
