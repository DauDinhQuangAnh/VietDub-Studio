from worker.db.database import get_session_factory
from worker.db.database import set_session_factory as set_session_factory
from worker.jobs.job_repository import JobRepository
from worker.voices.voice_repository import CustomVoiceRepository


def job_repo() -> JobRepository:
    return JobRepository(session_factory=get_session_factory())


def custom_voice_repo() -> CustomVoiceRepository:
    return CustomVoiceRepository(session_factory=get_session_factory())
