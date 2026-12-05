from ...models.recording.recording_status_model import CardStateType
from ..components.state.recording_card_state import RecordingCardState


class RecordingFilters:
    @staticmethod
    def _is_error_status(recording) -> bool:
        return RecordingCardState.get_card_state(recording) == CardStateType.ERROR

    @staticmethod
    def _is_live_status(recording) -> bool:
        return RecordingCardState.get_card_state(recording) == CardStateType.LIVE

    @staticmethod
    def _is_offline_status(recording) -> bool:
        return RecordingCardState.get_card_state(recording) == CardStateType.OFFLINE

    @staticmethod
    def _is_stopped_status(recording) -> bool:
        return RecordingCardState.get_card_state(recording) == CardStateType.STOPPED

    STATUS_FILTER_MAP = {
        "all": lambda rec: True,
        "recording": lambda rec: rec.is_recording,
        "living": lambda rec: RecordingFilters._is_live_status(rec),
        "error": lambda rec: RecordingFilters._is_error_status(rec),
        "offline": lambda rec: RecordingFilters._is_offline_status(rec),
        "stopped": lambda rec: RecordingFilters._is_stopped_status(rec),
    }

    @classmethod
    def get_status_filter_result(cls, recording, filter_type) -> bool:
        filter_func = cls.STATUS_FILTER_MAP.get(filter_type, lambda _: False)
        return filter_func(recording)

    @classmethod
    def get_platform_filter_result(cls, recording, platform_filter) -> bool:
        return platform_filter in ("all", recording.platform_key)

    @classmethod
    def should_show_recording(cls, filter_type, platform_filter, recording) -> bool:
        status_visible = cls.get_status_filter_result(recording, filter_type)
        platform_visible = cls.get_platform_filter_result(recording, platform_filter)
        return status_visible and platform_visible
