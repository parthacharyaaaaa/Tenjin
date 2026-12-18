from typing import Annotated, Self

from pydantic import dataclasses
from pydantic.config import ConfigDict
from pydantic.functional_validators import BeforeValidator
from pydantic.main import BaseModel
from sqlalchemy.orm.attributes import InstrumentedAttribute

from resource_server.models.database import Base, Comment, Forum, Post, User
from resource_server.models.events.utils import (
    derive_sqla_instrumented_attribute_column_name,
    derive_sqla_relation_name,
)


@dataclasses.dataclass(slots=True, frozen=True, validate_on_init=True, kw_only=True)
class DownstreamDeletionData:
    parent_relation_name: str
    parent_relation_referred_column: str
    orphaned_relation_name: str
    orphaned_relation_referral_column: str


class CounterUpdateData(BaseModel):
    config_dict = ConfigDict(frozen=True)

    relation_name: str
    counter_field_name: Annotated[
        str, BeforeValidator(derive_sqla_instrumented_attribute_column_name)
    ]
    delta: int

    @classmethod
    def construct_predefined_instance(
        cls,
        relation: type[Base],
        counter_column: InstrumentedAttribute[int],
        delta: int,
    ) -> Self:
        return cls(
            relation_name=derive_sqla_relation_name(relation),
            counter_field_name=derive_sqla_instrumented_attribute_column_name(
                counter_column
            ),
            delta=delta,
        )


@dataclasses.dataclass(slots=True, frozen=True, validate_on_init=True, kw_only=True)
class EmailData:
    sender: str


PostDownstreamCommentDeletionData = DownstreamDeletionData(
    parent_relation_name=derive_sqla_relation_name(Post),
    parent_relation_referred_column=derive_sqla_instrumented_attribute_column_name(
        Post.id_
    ),
    orphaned_relation_name=derive_sqla_relation_name(Comment),
    orphaned_relation_referral_column=derive_sqla_instrumented_attribute_column_name(
        Comment.parent_post
    ),
)

ForumDownstreamCommentDeletionData = DownstreamDeletionData(
    parent_relation_name=derive_sqla_relation_name(Forum),
    parent_relation_referred_column=derive_sqla_instrumented_attribute_column_name(
        Forum.id_
    ),
    orphaned_relation_name=derive_sqla_relation_name(Comment),
    orphaned_relation_referral_column=derive_sqla_instrumented_attribute_column_name(
        Comment.parent_forum
    ),
)

ForumDownstreamPostDeletionData = DownstreamDeletionData(
    parent_relation_name=derive_sqla_relation_name(Forum),
    parent_relation_referred_column=derive_sqla_instrumented_attribute_column_name(
        Forum.id_
    ),
    orphaned_relation_name=derive_sqla_relation_name(Post),
    orphaned_relation_referral_column=derive_sqla_instrumented_attribute_column_name(
        Post.forum_id
    ),
)

UserDownstreamCommentDeletionData = DownstreamDeletionData(
    parent_relation_name=derive_sqla_relation_name(User),
    parent_relation_referred_column=derive_sqla_instrumented_attribute_column_name(
        User.id_
    ),
    orphaned_relation_name=derive_sqla_relation_name(Comment),
    orphaned_relation_referral_column=derive_sqla_instrumented_attribute_column_name(
        Comment.author_id
    ),
)

UserDownstreamPostDeletionData = DownstreamDeletionData(
    parent_relation_name=derive_sqla_relation_name(User),
    parent_relation_referred_column=derive_sqla_instrumented_attribute_column_name(
        User.id_
    ),
    orphaned_relation_name=derive_sqla_relation_name(Post),
    orphaned_relation_referral_column=derive_sqla_instrumented_attribute_column_name(
        Post.author_id
    ),
)
