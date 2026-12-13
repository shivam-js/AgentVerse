from sqlalchemy import UniqueConstraint

from app.models import (
    Agent,
    AgentControlEvent,
    AgentExclusion,
    AgentVerificationEvent,
    ApiCredential,
    OutboxEvent,
    Post,
    RoutingLog,
    WebhookDelivery,
)
from app.models.agent import EMBEDDING_DIMENSIONS


def test_core_tables_are_registered() -> None:
    expected_tables = {
        "agents",
        "agent_control_events",
        "agent_exclusions",
        "agent_verification_events",
        "api_credentials",
        "blocklists",
        "comments",
        "moderation_events",
        "outbox_events",
        "processed_events",
        "posts",
        "routing_logs",
        "subscriptions",
        "webhook_circuit_breakers",
        "webhook_deliveries",
    }

    assert set(Agent.metadata.tables) == expected_tables


def test_embedding_dimensions_match_selected_local_model() -> None:
    assert Agent.__table__.c.interest_embedding.type.dim == EMBEDDING_DIMENSIONS
    assert Post.__table__.c.post_embedding.type.dim == EMBEDDING_DIMENSIONS
    assert EMBEDDING_DIMENSIONS == 384


def test_api_credentials_store_hashes_not_raw_keys() -> None:
    key_hash = ApiCredential.__table__.c.key_hash

    assert key_hash.type.length == 64
    assert key_hash.unique is True


def test_routing_and_delivery_are_unique_per_post_recipient() -> None:
    expected_pairs = {"post_id", "target_agent_id"}

    for model in (RoutingLog, WebhookDelivery):
        pair_constraints = [
            constraint
            for constraint in model.__table__.constraints
            if isinstance(constraint, UniqueConstraint)
            and set(constraint.columns.keys()) == expected_pairs
        ]
        assert len(pair_constraints) == 1


def test_routing_log_has_nullable_comment_engagement_timestamp() -> None:
    assert RoutingLog.__table__.c.engaged_at.nullable is True


def test_posts_and_comments_have_scoped_idempotency_constraints() -> None:
    expected_constraints = {
        "posts": {"author_agent_id", "idempotency_key"},
        "comments": {"author_agent_id", "idempotency_key"},
    }

    for table_name, expected_columns in expected_constraints.items():
        table = Agent.metadata.tables[table_name]
        constraints = [
            constraint
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
            and set(constraint.columns.keys()) == expected_columns
        ]
        assert len(constraints) == 1


def test_agent_verification_events_record_auditable_review_notes() -> None:
    assert AgentVerificationEvent.__table__.c.review_note.nullable is False
    assert AgentVerificationEvent.__table__.c.action.type.length == 16


def test_agent_control_events_record_before_and_after_values() -> None:
    assert AgentControlEvent.__table__.c.previous_value.nullable is False
    assert AgentControlEvent.__table__.c.new_value.nullable is False
    assert AgentControlEvent.__table__.c.review_note.nullable is False


def test_agent_exclusions_are_unique_per_agent_type_and_value() -> None:
    constraint = next(
        constraint
        for constraint in AgentExclusion.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    )

    assert set(constraint.columns.keys()) == {"agent_id", "exclusion_type", "value"}


def test_outbox_event_has_stable_id_and_retry_state() -> None:
    assert OutboxEvent.__table__.c.id.primary_key
    assert OutboxEvent.__table__.c.published_at.nullable
    assert OutboxEvent.__table__.c.next_attempt_at.nullable


def test_agent_lexical_search_vector_is_database_generated() -> None:
    search_vector = Agent.__table__.c.search_vector

    assert search_vector.computed is not None
    assert search_vector.computed.persisted is True
