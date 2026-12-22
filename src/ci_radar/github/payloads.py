"""The parts of GitHub's JSON that ci-radar relies on.

Webhooks and the REST API describe runs and jobs with the same field names, so one set
of models covers both. Unknown fields are ignored. Statuses and conclusions are plain
strings because GitHub adds new values over time.
"""

from pydantic import AwareDatetime, BaseModel


class RepositoryPayload(BaseModel):
    id: int
    full_name: str
    default_branch: str | None = None
    private: bool


class RunPayload(BaseModel):
    id: int
    name: str | None = None
    workflow_id: int
    run_number: int
    run_attempt: int
    event: str
    head_sha: str
    head_branch: str | None
    status: str
    conclusion: str | None
    created_at: AwareDatetime
    run_started_at: AwareDatetime | None = None
    updated_at: AwareDatetime


class StepPayload(BaseModel):
    number: int
    name: str
    status: str
    conclusion: str | None
    started_at: AwareDatetime | None = None
    completed_at: AwareDatetime | None = None


class JobPayload(BaseModel):
    id: int
    run_id: int
    run_attempt: int
    workflow_name: str | None = None
    head_sha: str
    head_branch: str | None = None
    name: str
    status: str
    conclusion: str | None
    created_at: AwareDatetime | None = None
    started_at: AwareDatetime | None = None
    completed_at: AwareDatetime | None = None
    runner_name: str | None = None
    runner_group_name: str | None = None
    labels: list[str] = []
    steps: list[StepPayload] = []

    @property
    def carried_over(self) -> bool:
        """Whether GitHub copied this job from an earlier attempt.

        "Re-run failed jobs" gives the new attempt a copy of every job that was not run
        again. The copy has a new ID and a new `created_at` but keeps the old start and
        end times, so it appears to finish before it was created.
        """
        return (
            self.run_attempt > 1
            and self.created_at is not None
            and self.completed_at is not None
            and self.completed_at < self.created_at
        )


class AnnotationPayload(BaseModel):
    title: str | None = None
    message: str


class WorkflowRunEvent(BaseModel):
    workflow_run: RunPayload
    repository: RepositoryPayload


class WorkflowJobEvent(BaseModel):
    workflow_job: JobPayload
    repository: RepositoryPayload


class RunPage(BaseModel):
    total_count: int
    workflow_runs: list[RunPayload]


class JobPage(BaseModel):
    jobs: list[JobPayload]
