"""Model registry — lazy-initialized on first access."""
from functools import cached_property
from sqlalchemy import Column, DateTime
from sqlalchemy.sql import func


class ModelRegistry:
    """Registry of all app models. Cached on first access."""

    @cached_property
    def Dataset(self):
        from app.models.dataset import Dataset
        return Dataset

    @cached_property
    def ProjectDataset(self):
        from app.models.project_dataset import ProjectDataset
        return ProjectDataset

    @cached_property
    def Project(self):
        from app.models.project import Project
        return Project

    @cached_property
    def PullRequestTrigger(self):
        from app.models.pull_request_trigger import PullRequestTrigger
        return PullRequestTrigger

    @cached_property
    def PullRequest(self):
        from app.models.pull_request import PullRequest
        return PullRequest

    @cached_property
    def PullRequestResult(self):
        from app.models.pull_request_result import PullRequestResult
        return PullRequestResult

    @cached_property
    def Task(self):
        from app.models.task import Task
        return Task

    @cached_property
    def TaskSpec(self):
        from app.models.task_spec import TaskSpec
        return TaskSpec

    @cached_property
    def GitProvider(self):
        from app.models.git_provider import GitProvider
        return GitProvider

    @cached_property
    def TriggerRepository(self):
        from app.models.trigger_repository import TriggerRepository
        return TriggerRepository

    @cached_property
    def ProjectTriggerRepository(self):
        from app.models.project_trigger_repository import ProjectTriggerRepository
        return ProjectTriggerRepository

    @cached_property
    def ResultsRepository(self):
        from app.models.results_repository import ResultsRepository
        return ResultsRepository

    @cached_property
    def ProjectResultsRepository(self):
        from app.models.project_results_repository import ProjectResultsRepository
        return ProjectResultsRepository

    @cached_property
    def ResultsBackend(self):
        from app.models.results_backend import ResultsBackend
        return ResultsBackend

    @cached_property
    def ApiRequestTrigger(self):
        from app.models.api_request_trigger import ApiRequestTrigger
        return ApiRequestTrigger

    @cached_property
    def Trigger(self):
        from app.models.trigger import Trigger
        return Trigger

    @cached_property
    def Result(self):
        from app.models.result import Result
        return Result

    @cached_property
    def ProjectSecret(self):
        from app.models.project_secret import ProjectSecret
        return ProjectSecret

    @cached_property
    def Secret(self):
        from app.models.secret import Secret
        return Secret

    @cached_property
    def Grant(self):
        from app.models.grant import Grant
        return Grant

    @cached_property
    def NodeSetting(self):
        from app.models.node_setting import NodeSetting
        return NodeSetting

    @cached_property
    def SettingGroup(self):
        from app.models.setting_group import SettingGroup
        return SettingGroup

    @cached_property
    def PolicyVersion(self):
        from app.models.policy_version import PolicyVersion
        return PolicyVersion

    @cached_property
    def User(self):
        from app.models.user import User
        return User


class SqlaColumn:
    """Factory for standardized column definitions shared across models."""

    def created_at(self, **kwargs) -> Column:
        return Column(
            DateTime(timezone=False),
            nullable=False,
            server_default=func.now(),
            **kwargs
        )

    def updated_at(self, **kwargs) -> Column:
        return Column(
            DateTime(timezone=False),
            nullable=False,
            server_default=func.now(),
            onupdate=func.now(),
            **kwargs
        )


Models = ModelRegistry()
sqla_column = SqlaColumn()
__all__ = ['sqla_column', 'SqlaColumn', 'ModelRegistry', 'Models']


# Force eager import of all models to register them with SQLA before mapper configuration
# This ensures string-based relationships can be resolved to avoid circular dependencies.
_ = (
    Models.User,
    Models.Grant,
    Models.PolicyVersion,
    Models.NodeSetting,
    Models.SettingGroup,
    Models.Dataset,
    Models.ProjectDataset,
    Models.Project,
    Models.PullRequest,
    Models.PullRequestTrigger,
    Models.Task,
    Models.GitProvider,
    Models.TriggerRepository,
    Models.ProjectTriggerRepository,
    Models.ResultsRepository,
    Models.ProjectResultsRepository,
    Models.ResultsBackend,
    Models.ApiRequestTrigger,
    Models.Trigger,
    Models.Secret,
    Models.ProjectSecret,
    Models.Result,
    Models.PullRequestResult,
)
