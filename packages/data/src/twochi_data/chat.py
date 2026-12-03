"""The chat's conversations and messages, and the rendered Fichas they point to:
hand-written SQL that returns domain and application types.

RLS keeps each person to their own conversations and messages (migration
20261128000300), and no token reads a rendered Ficha back (migration 20261128000200).
"""

import json
from collections.abc import Sequence
from datetime import datetime
from typing import cast

from twochi_application.ports import (
    ChatMessage,
    ChatSetting,
    Claim,
    ConversationHistory,
    HistoryLine,
    MessageRole,
    MessageStatus,
    StoredClaim,
    VoiceReply,
)
from twochi_data.sql import (
    Connection,
    Row,
    int_at,
    moment_at,
    optional_int_at,
    optional_text_at,
    text_at,
    uuid_at,
)
from twochi_domain.catalog import item_key
from twochi_domain.chat import ChatMode
from twochi_domain.errors import TwochiError
from twochi_domain.ids import ConversationId, PersonaVersionId, PetId, UserId
from twochi_domain.persona import RenderedPersona
from twochi_domain.proposals import DroppedProposal
from twochi_domain.turn import (
    ActionKind,
    Animation,
    Emotion,
    ProposedAction,
    Turn,
)

# The key is per person; the conversation says to which pet it was said.
_CLAIM_OF = """
select m.id, m.conversation_id, c.pet_id, m.content, m.status, m.created_at,
       r.content as reply_text, r.emotion, r.animation,
       r.proposed_actions::text as proposed_actions
from app.messages m
join app.conversations c on c.id = m.conversation_id
left join app.messages r on r.reply_to = m.id
where m.user_id = $1 and m.client_message_id = $2
"""

_OPEN = """
select c.id
from app.conversations c
where c.user_id = $1 and c.pet_id = $2 and c.mode = $3 and c.last_message_at >= $4
order by c.last_message_at desc
limit 1
"""

# The couple comes from the pet, so the caller never names it.
_START = """
insert into app.conversations
  (couple_id, pet_id, user_id, mode, started_at, last_message_at, created_at)
select p.couple_id, p.id, $2, $3, $4, $4, $4
from app.pets p
where p.id = $1
returning id
"""

# The couple's zone and the display names of the pet's two people, all readable by
# anyone of the couple under its RLS.
_SETTING = """
select c.timezone, represented.display_name as person_name,
       caretaker.display_name as speaker_name
from app.pets p
join app.couples c on c.id = p.couple_id
join app.profiles represented on represented.user_id = p.represents_user_id
join app.profiles caretaker on caretaker.user_id = p.caretaker_user_id
where p.id = $1
"""

# The summary of the oldest messages, and how far it reaches.
_SUMMARY = """
select c.summary, c.summary_through_message_id
from app.conversations c
where c.id = $1
"""

# The last answered exchange each way after the summary: the person's messages that the
# voice answered and its answers. Never one still pending, nor one that got the fixed
# phrase, nor that phrase: the voice did not say it.
_RECENT = """
select role, content
from (
  select m.id, m.role, m.content
  from app.messages m
  left join app.messages asked on asked.id = m.reply_to
  where m.conversation_id = $1
    and m.id > coalesce($3::bigint, 0)
    and coalesce(asked.status, m.status) = 'done'
    and m.forgotten_at is null
  order by m.id desc
  limit $2
) last
order by id
"""

_MESSAGES = """
select m.id, m.role, m.content, m.status, m.emotion, m.animation, m.created_at
from app.messages m
where m.conversation_id = $1
order by m.id
"""

# One statement: the pending message and the conversation's last activity.
_CLAIM = """
with claimed as (
  insert into app.messages
    (couple_id, conversation_id, user_id, role, content, status, client_message_id,
     created_at)
  select c.couple_id, c.id, $2, 'user', $4, 'pending', $3, $5
  from app.conversations c
  where c.id = $1
  on conflict (user_id, client_message_id) do nothing
  returning id
), touched as (
  update app.conversations set last_message_at = $5
  where id = $1 and exists (select 1 from claimed)
)
select id from claimed
"""

_DONE = """
update app.messages set status = 'done'
where id = $1 and status = 'pending'
"""

_ANSWER = """
with answered as (
  insert into app.messages
    (couple_id, conversation_id, user_id, role, content, reply_to, emotion,
     animation, proposed_actions, dropped_actions, persona_version_id, prompt_version,
     model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
     cost_usd, latency_ms, stop_reason, trace_id, created_at)
  select c.couple_id, c.id, $2, 'pet', $3, $4, $5, $6, $7::jsonb, $8::jsonb, $9, $10,
         $11, $12, $13, $14, $15, $16, $17, $18, $19, $20
  from app.conversations c
  where c.id = $1
)
update app.conversations set last_message_at = $20 where id = $1
"""

# Only a message that still waits and has no answer: one that landed while the claim
# was being given up keeps it.
_FAIL = """
update app.messages m set status = 'failed'
where m.id = $1 and m.status = 'pending'
  and not exists (select 1 from app.messages r where r.reply_to = m.id)
"""

# The pet's current Ficha is its last version: going back to an older text is a new
# version, not that row again, so a version is replaced the day the next is born.
_LAST_VERSION = """
select v.id, v.content_hash from app.persona_versions v
where v.pet_id = $1
order by v.version desc
limit 1
"""

# A Ficha that came back is stored once per time it came back: the latest is the one
# the mirror cites.
_VERSION_OF = """
select v.id from app.persona_versions v
where v.pet_id = $1 and v.content_hash = $2
order by v.version desc
limit 1
"""

# Numbered after the pet's last version. The turn holds the pet's lock, so two turns
# never compute the same number.
_ADD_VERSION = """
insert into app.persona_versions
  (couple_id, pet_id, version, rendered, content_hash, created_at)
select p.couple_id, p.id,
       coalesce((select max(v.version) from app.persona_versions v
                 where v.pet_id = p.id), 0) + 1,
       $2, $3, $4
from app.pets p
where p.id = $1
returning id
"""


# Only the text goes: the hash, the token count and the number stay, so the messages
# that cite a version stay whole. A version is replaced when the next one is born; the
# last one has no next and is never touched. The policy of the worker's role says the
# same, with the database's own clock.
_CLEAR = """
update app.persona_versions v
set rendered = null, rendered_purged_at = $2
where v.rendered_purged_at is null
  and (
    select n.created_at from app.persona_versions n
    where n.pet_id = v.pet_id and n.version > v.version
    order by n.version
    limit 1
  ) < $1
returning v.id
"""


class PostgresChatRepository:
    """The transaction's actor's own conversations and messages."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def claim_of(
        self, user: UserId, client_message_id: str
    ) -> StoredClaim | None:
        """The message the person sent with this key, if any."""
        rows = await self._connection.fetch(_CLAIM_OF, user, client_message_id)
        return _to_claim(rows[0]) if rows else None

    async def open_conversation(
        self, pet_id: PetId, user: UserId, mode: ChatMode, *, since: datetime
    ) -> ConversationId | None:
        """The person's latest conversation with the pet in this mode, if its last
        message came at or after `since`."""
        rows = await self._connection.fetch(_OPEN, user, pet_id, mode.value, since)
        return ConversationId(uuid_at(rows[0], "id")) if rows else None

    async def setting(self, pet_id: PetId) -> ChatSetting | None:
        """The couple's time zone and the names of the pet's two people; None if
        hidden."""
        rows = await self._connection.fetch(_SETTING, pet_id)
        if not rows:
            return None
        return ChatSetting(
            timezone=text_at(rows[0], "timezone"),
            person_name=text_at(rows[0], "person_name"),
            speaker_name=text_at(rows[0], "speaker_name"),
        )

    async def start_conversation(
        self, pet_id: PetId, user: UserId, mode: ChatMode, *, at: datetime
    ) -> ConversationId:
        """A new conversation of the person with the pet."""
        rows = await self._connection.fetch(_START, pet_id, user, mode.value, at)
        return ConversationId(uuid_at(rows[0], "id"))

    async def history(
        self, conversation_id: ConversationId, *, limit: int
    ) -> ConversationHistory:
        """What the voice hears of the conversation: its summary, if any, and the last
        `limit` answered messages after it that were not forgotten, oldest first."""
        found = await self._connection.fetch(_SUMMARY, conversation_id)
        through = (
            optional_int_at(found[0], "summary_through_message_id") if found else None
        )
        rows = await self._connection.fetch(_RECENT, conversation_id, limit, through)
        return ConversationHistory(
            summary=optional_text_at(found[0], "summary") if found else None,
            lines=tuple(
                HistoryLine(MessageRole(text_at(row, "role")), text_at(row, "content"))
                for row in rows
            ),
        )

    async def messages(
        self, conversation_id: ConversationId
    ) -> tuple[ChatMessage, ...]:
        """Every message of the conversation, oldest first."""
        rows = await self._connection.fetch(_MESSAGES, conversation_id)
        return tuple(_to_message(row) for row in rows)

    async def claim(
        self,
        conversation_id: ConversationId,
        user: UserId,
        client_message_id: str,
        text: str,
        *,
        at: datetime,
    ) -> Claim | None:
        """Store the person's message as pending; None if they already used the key."""
        rows = await self._connection.fetch(
            _CLAIM, conversation_id, user, client_message_id, text, at
        )
        if not rows:
            return None
        return Claim(message_id=int_at(rows[0], "id"), conversation_id=conversation_id)

    async def complete(
        self,
        claim: Claim,
        user: UserId,
        reply: VoiceReply,
        persona_version: PersonaVersionId | None,
        *,
        at: datetime,
        dropped: Sequence[DroppedProposal] = (),
    ) -> bool:
        """Mark a pending message done and store the pet's answer to it, with the
        proposals the engine dropped from it; False, and nothing stored, if it no
        longer waits."""
        status = await self._connection.execute(_DONE, claim.message_id)
        if status == "UPDATE 0":
            return False
        await self._answer(
            claim,
            user,
            reply.turn,
            persona_version,
            at=at,
            reply=reply,
            dropped=dropped,
        )
        return True

    async def _answer(
        self,
        claim: Claim,
        user: UserId,
        turn: Turn,
        persona_version: PersonaVersionId | None,
        *,
        at: datetime,
        reply: VoiceReply | None = None,
        dropped: Sequence[DroppedProposal] = (),
    ) -> None:
        usage = None if reply is None else reply.usage
        await self._connection.execute(
            _ANSWER,
            claim.conversation_id,
            user,
            turn.text,
            claim.message_id,
            turn.emotion.value,
            turn.animation.value,
            _actions_json(turn),
            _dropped_json(dropped),
            persona_version,
            None if reply is None else reply.prompt_version,
            None if reply is None else reply.model,
            None if usage is None else usage.input_tokens,
            None if usage is None else usage.output_tokens,
            None if usage is None else usage.cache_read_tokens,
            None if usage is None else usage.cache_write_tokens,
            None if usage is None else usage.cost_usd,
            None if reply is None else reply.latency_ms,
            None if reply is None else reply.stop_reason,
            None if reply is None else reply.trace_id,
            at,
        )

    async def fail(
        self,
        claim: Claim,
        user: UserId,
        turn: Turn,
        persona_version: PersonaVersionId | None,
        *,
        at: datetime,
    ) -> bool:
        """Mark a pending message failed and store the fixed phrase as the pet's answer
        to it; False, and nothing stored, if it no longer waits or already has an
        answer. No model, cost or reason: why it failed stays out of what the speaker
        reads (ADR 0018)."""
        if await self._connection.execute(_FAIL, claim.message_id) == "UPDATE 0":
            return False
        await self._answer(claim, user, turn, persona_version, at=at)
        return True


class PostgresPersonaVersionRepository:
    """The rendered Fichas of the pets of the actor's couple, written only by the
    caretaker. Only ids come back: no token reads the rendered text."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def resolve(
        self, pet_id: PetId, rendered: RenderedPersona, *, at: datetime
    ) -> PersonaVersionId:
        """The pet's current version if it has this content, else a new one stored as
        its next."""
        last = await self._connection.fetch(_LAST_VERSION, pet_id)
        if last and text_at(last[0], "content_hash") == rendered.content_hash:
            return PersonaVersionId(uuid_at(last[0], "id"))
        rows = await self._connection.fetch(
            _ADD_VERSION, pet_id, rendered.text, rendered.content_hash, at
        )
        return PersonaVersionId(uuid_at(rows[0], "id"))

    async def find(
        self, pet_id: PetId, rendered: RenderedPersona
    ) -> PersonaVersionId | None:
        """The version with this content if it is already stored, or None."""
        rows = await self._connection.fetch(_VERSION_OF, pet_id, rendered.content_hash)
        return PersonaVersionId(uuid_at(rows[0], "id")) if rows else None

    async def purge_replaced(self, *, replaced_before: datetime, at: datetime) -> int:
        """Clear the text of the versions replaced before `replaced_before`; how
        many."""
        rows = await self._connection.fetch(_CLEAR, replaced_before, at)
        return len(rows)


def _actions_json(turn: Turn) -> str:
    return json.dumps([_action_json(a) for a in turn.proposed_actions])


def _dropped_json(dropped: Sequence[DroppedProposal]) -> str:
    return json.dumps(
        [
            {
                **_action_json(d.proposal),
                "reason": d.reason.value,
                "rejection": None if d.rejection is None else d.rejection.value,
            }
            for d in dropped
        ]
    )


def _action_json(action: ProposedAction) -> dict[str, str | None]:
    return {
        "kind": action.kind.value,
        "item": None if action.item is None else action.item.value,
    }


def stored_buttons(raw: str) -> tuple[ProposedAction, ...]:
    # The buttons stored with an answer. One that no longer reads (an item the
    # catalogue lost, a kind the engine dropped) is not offered: a button must be ready
    # for the care route.
    stored: object = json.loads(raw)
    if not isinstance(stored, list):
        raise UnexpectedProposalsError
    buttons: list[ProposedAction] = []
    for entry in cast(list[object], stored):
        if not isinstance(entry, dict):
            raise UnexpectedProposalsError
        fields = cast(dict[str, object], entry)
        kind, item = fields.get("kind"), fields.get("item")
        known = item_key(item) if isinstance(item, str) else None
        if not isinstance(kind, str) or kind not in ActionKind:
            continue
        if item is not None and known is None:
            continue
        buttons.append(ProposedAction(ActionKind(kind), known))
    return tuple(buttons)


class UnexpectedProposalsError(TwochiError):
    """Stored proposals that are not a list of objects: a schema drift."""


def _to_claim(row: Row) -> StoredClaim:
    reply_text = optional_text_at(row, "reply_text")
    reply = None
    if reply_text is not None:
        reply = Turn(
            emotion=Emotion(text_at(row, "emotion")),
            animation=Animation(text_at(row, "animation")),
            text=reply_text,
            proposed_actions=stored_buttons(text_at(row, "proposed_actions")),
        )
    return StoredClaim(
        message_id=int_at(row, "id"),
        conversation_id=ConversationId(uuid_at(row, "conversation_id")),
        pet_id=PetId(uuid_at(row, "pet_id")),
        text=text_at(row, "content"),
        status=MessageStatus(text_at(row, "status")),
        created_at=moment_at(row, "created_at"),
        reply=reply,
    )


def _to_message(row: Row) -> ChatMessage:
    status, emotion = optional_text_at(row, "status"), optional_text_at(row, "emotion")
    animation = optional_text_at(row, "animation")
    return ChatMessage(
        id=int_at(row, "id"),
        role=MessageRole(text_at(row, "role")),
        text=text_at(row, "content"),
        status=None if status is None else MessageStatus(status),
        emotion=None if emotion is None else Emotion(emotion),
        animation=None if animation is None else Animation(animation),
        created_at=moment_at(row, "created_at"),
    )
