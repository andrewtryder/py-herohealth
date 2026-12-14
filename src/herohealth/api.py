"""Wrappers over observed HeroConnect `/frontend/*` paths (sync and async).

Extracted endpoint names are research leads, not verified protocol contracts.
Mutating helpers remain available but are safety-sensitive — prefer
snapshot -> restore for live experiments (see ``scripts/reversible_lab.py``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import endpoints

if TYPE_CHECKING:
    from .async_client import AsyncHeroClient
    from .client import HeroClient


class _API:
    def __init__(self, client: HeroClient) -> None:
        self._c = client

    def _g(self, path: str, **kw: Any) -> Any:
        return self._c.get_json(path, **kw)

    def _p(self, path: str, body: Any = None, **kw: Any) -> Any:
        return self._c.post_json(path, body, **kw)

    def _patch(self, path: str, body: Any = None, **kw: Any) -> Any:
        return self._c.patch_json(path, body, **kw)


class _AsyncAPI:
    def __init__(self, client: AsyncHeroClient) -> None:
        self._c = client

    async def _g(self, path: str, **kw: Any) -> Any:
        return await self._c.get_json(path, **kw)

    async def _p(self, path: str, body: Any = None, **kw: Any) -> Any:
        return await self._c.post_json(path, body, **kw)

    async def _patch(self, path: str, body: Any = None, **kw: Any) -> Any:
        return await self._c.patch_json(path, body, **kw)


class UserAPI(_API):
    """Operations for user endpoints."""

    def status(self, *, account_id: str | None = None) -> Any:
        return self._g(endpoints.USER_STATUS, account_id=account_id)

    def details(self) -> Any:
        return self._g(endpoints.USER_DETAILS)

    def details_v4(self) -> Any:
        return self._g(endpoints.USER_DETAILS_V4)

    def flags(self) -> Any:
        return self._g(endpoints.USER_FLAGS)

    def tokens(self) -> Any:
        return self._p(endpoints.USER_TOKENS)

    def session_start(self) -> Any:
        return self._p(endpoints.SESSION_START)

    def logout(self) -> Any:
        return self._p(endpoints.LOGOUT)

    def acceptance(self) -> Any:
        return self._g(endpoints.USER_ACCEPTANCE)

    def owner_details(self) -> Any:
        return self._g(endpoints.OWNER_DETAILS)

    def set_email(self, body: Any) -> Any:
        return self._p(endpoints.SET_EMAIL, body)

    def set_mobile(self, body: Any) -> Any:
        return self._p(endpoints.SET_MOBILE, body)

    def set_name(self, body: Any) -> Any:
        return self._p(endpoints.SET_NAME, body)

    def set_password(self, body: Any) -> Any:
        """DANGEROUS — never call against a live account from automation."""
        return self._p(endpoints.SET_PASSWORD, body)

    def set_flag(self, body: Any) -> Any:
        return self._p(endpoints.SET_USER_FLAG, body)

    def signature(self) -> Any:
        return self._g(endpoints.SIGNATURE)

    def insurance(self) -> Any:
        return self._g(endpoints.INSURANCE)

    def resend_activation_code(self, body: Any = None) -> Any:
        return self._p(endpoints.RESEND_ACTIVATION_CODE, body)


class AsyncUserAPI(_AsyncAPI):
    """Async operations for user endpoints."""

    async def status(self, *, account_id: str | None = None) -> Any:
        return await self._g(endpoints.USER_STATUS, account_id=account_id)

    async def details(self) -> Any:
        return await self._g(endpoints.USER_DETAILS)

    async def details_v4(self) -> Any:
        return await self._g(endpoints.USER_DETAILS_V4)

    async def flags(self) -> Any:
        return await self._g(endpoints.USER_FLAGS)

    async def tokens(self) -> Any:
        return await self._p(endpoints.USER_TOKENS)

    async def session_start(self) -> Any:
        return await self._p(endpoints.SESSION_START)

    async def logout(self) -> Any:
        return await self._p(endpoints.LOGOUT)

    async def acceptance(self) -> Any:
        return await self._g(endpoints.USER_ACCEPTANCE)

    async def owner_details(self) -> Any:
        return await self._g(endpoints.OWNER_DETAILS)

    async def set_email(self, body: Any) -> Any:
        return await self._p(endpoints.SET_EMAIL, body)

    async def set_mobile(self, body: Any) -> Any:
        return await self._p(endpoints.SET_MOBILE, body)

    async def set_name(self, body: Any) -> Any:
        return await self._p(endpoints.SET_NAME, body)

    async def set_password(self, body: Any) -> Any:
        """DANGEROUS — never call against a live account from automation."""
        return await self._p(endpoints.SET_PASSWORD, body)

    async def set_flag(self, body: Any) -> Any:
        return await self._p(endpoints.SET_USER_FLAG, body)

    async def signature(self) -> Any:
        return await self._g(endpoints.SIGNATURE)

    async def insurance(self) -> Any:
        return await self._g(endpoints.INSURANCE)

    async def resend_activation_code(self, body: Any = None) -> Any:
        return await self._p(endpoints.RESEND_ACTIVATION_CODE, body)


class HomeAPI(_API):
    """Operations for home endpoints."""

    def doses(self) -> Any:
        return self._g(endpoints.HOME_DOSES)

    def events(self) -> Any:
        return self._g(endpoints.HOME_EVENTS)

    def viewed_interactions(self) -> Any:
        return self._g(endpoints.HOME_VIEWED_INTERACTIONS)


class AsyncHomeAPI(_AsyncAPI):
    """Async operations for home endpoints."""

    async def doses(self) -> Any:
        return await self._g(endpoints.HOME_DOSES)

    async def events(self) -> Any:
        return await self._g(endpoints.HOME_EVENTS)

    async def viewed_interactions(self) -> Any:
        return await self._g(endpoints.HOME_VIEWED_INTERACTIONS)


class DeviceAPI(_API):
    """Operations for device endpoints."""

    def last_d2d_config(self) -> Any:
        return self._g(endpoints.LAST_D2D_CONFIG)

    def check_offline(self) -> Any:
        return self._g(endpoints.CHECK_HERO_OFFLINE)

    def check_app_version(self) -> Any:
        return self._g(endpoints.CHECK_APP_VERSION, auth=False, account_id="")

    def set_d2d_config(self, body: Any) -> Any:
        """DANGEROUS without snapshot restore — can change live device config."""
        return self._p(endpoints.SET_D2D_CONFIG, body)

    def set_app_based_dispense(self, body: Any) -> Any:
        """DANGEROUS — changes dispense behavior."""
        return self._p(endpoints.SET_APP_BASED_DISPENSE, body)

    def pair_by_pin(self, body: Any) -> Any:
        """DANGEROUS — pairing mutation."""
        return self._p(endpoints.PAIR_BY_PIN, body)

    def safe_pair_by_pin(self, body: Any) -> Any:
        """DANGEROUS — pairing mutation."""
        return self._p(endpoints.SAFE_PAIR_BY_PIN, body)

    def reconnect(self) -> Any:
        return self._p(endpoints.RECONNECT)

    def init_data_transfer(self) -> Any:
        return self._p(endpoints.INIT_DATA_TRANSFER)

    def fw_supported_features(self) -> Any:
        return self._g(endpoints.FW_SUPPORTED_FEATURES)

    def unpaired_devices(self) -> Any:
        return self._g(endpoints.UNPAIRED_DEVICES)

    def device_status_check(self) -> Any:
        return self._p(endpoints.DEVICE_STATUS_CHECK)

    def pairing_intent(self) -> Any:
        return self._p(endpoints.PAIRING_INTENT)

    def fre_pairing_intent(self) -> Any:
        return self._p(endpoints.FRE_PAIRING_INTENT)

    def device_user_relation(self) -> Any:
        return self._p(endpoints.DEVICE_USER_RELATION)

    def notification_response(self, body: Any = None) -> Any:
        return self._p(endpoints.NOTIFICATION_RESPONSE, body)


class AsyncDeviceAPI(_AsyncAPI):
    """Async operations for device endpoints."""

    async def last_d2d_config(self) -> Any:
        return await self._g(endpoints.LAST_D2D_CONFIG)

    async def check_offline(self) -> Any:
        return await self._g(endpoints.CHECK_HERO_OFFLINE)

    async def check_app_version(self) -> Any:
        return await self._g(endpoints.CHECK_APP_VERSION, auth=False, account_id="")

    async def set_d2d_config(self, body: Any) -> Any:
        """DANGEROUS without snapshot restore — can change live device config."""
        return await self._p(endpoints.SET_D2D_CONFIG, body)

    async def set_app_based_dispense(self, body: Any) -> Any:
        """DANGEROUS — changes dispense behavior."""
        return await self._p(endpoints.SET_APP_BASED_DISPENSE, body)

    async def pair_by_pin(self, body: Any) -> Any:
        """DANGEROUS — pairing mutation."""
        return await self._p(endpoints.PAIR_BY_PIN, body)

    async def safe_pair_by_pin(self, body: Any) -> Any:
        """DANGEROUS — pairing mutation."""
        return await self._p(endpoints.SAFE_PAIR_BY_PIN, body)

    async def reconnect(self) -> Any:
        return await self._p(endpoints.RECONNECT)

    async def init_data_transfer(self) -> Any:
        return await self._p(endpoints.INIT_DATA_TRANSFER)

    async def fw_supported_features(self) -> Any:
        return await self._g(endpoints.FW_SUPPORTED_FEATURES)

    async def unpaired_devices(self) -> Any:
        return await self._g(endpoints.UNPAIRED_DEVICES)

    async def device_status_check(self) -> Any:
        return await self._p(endpoints.DEVICE_STATUS_CHECK)

    async def pairing_intent(self) -> Any:
        return await self._p(endpoints.PAIRING_INTENT)

    async def fre_pairing_intent(self) -> Any:
        return await self._p(endpoints.FRE_PAIRING_INTENT)

    async def device_user_relation(self) -> Any:
        return await self._p(endpoints.DEVICE_USER_RELATION)

    async def notification_response(self, body: Any = None) -> Any:
        return await self._p(endpoints.NOTIFICATION_RESPONSE, body)


class MedicationAPI(_API):
    """Operations for medication endpoints."""

    def config_current(self) -> Any:
        return self._g(endpoints.USER_CONFIG_CURRENT)

    def config_unfinished(self) -> Any:
        return self._g(endpoints.USER_CONFIG_UNFINISHED)

    def add_pill(self, body: Any) -> Any:
        return self._p(endpoints.USER_CONFIG_ADD_PILL, body)

    def activate(self, body: Any = None) -> Any:
        """DANGEROUS — applies unfinished config to live slots."""
        return self._p(endpoints.USER_CONFIG_ACTIVATE, body)

    def d2d_pill(self) -> Any:
        return self._p(endpoints.USER_CONFIG_D2D_PILL)

    def d2d_pin(self, body: Any = None) -> Any:
        return self._p(endpoints.USER_CONFIG_D2D_PIN, body)

    def pill_stats(self) -> Any:
        return self._p(endpoints.PILL_STATS)

    def pills_by_schedules(self) -> Any:
        return self._g(endpoints.PILLS_BY_SCHEDULES)

    def taken_slots(self) -> Any:
        return self._g(endpoints.TAKEN_SLOTS)

    def pills_for_refill(self) -> Any:
        return self._g(endpoints.PILLS_FOR_REFILL)

    def pill_images_edit(self, body: Any = None) -> Any:
        return self._p(endpoints.PILL_IMAGES_EDIT, body)

    def set_parental_lock(self, body: Any) -> Any:
        return self._p(endpoints.SET_PARENTAL_LOCK, body)

    def pill_properties_read(self) -> Any:
        return self._g(endpoints.PILL_PROPERTIES_READ)

    def pill_remaining_days(self) -> Any:
        return self._g(endpoints.PILL_REMAINING_DAYS)

    def pill_set_properties(self, body: Any) -> Any:
        return self._p(endpoints.PILL_SET_PROPERTIES, body)

    def share_med_list_pdf(self) -> Any:
        return self._g(endpoints.SHARE_MED_LIST_PDF)

    def pill_slots_out_to_in(self, body: Any = None) -> Any:
        return self._p(endpoints.PILL_SLOTS_OUT_TO_IN, body)

    def pill_slots_in_to_out(self, body: Any = None) -> Any:
        return self._p(endpoints.PILL_SLOTS_IN_TO_OUT, body)


class AsyncMedicationAPI(_AsyncAPI):
    """Async operations for medication endpoints."""

    async def config_current(self) -> Any:
        return await self._g(endpoints.USER_CONFIG_CURRENT)

    async def config_unfinished(self) -> Any:
        return await self._g(endpoints.USER_CONFIG_UNFINISHED)

    async def add_pill(self, body: Any) -> Any:
        return await self._p(endpoints.USER_CONFIG_ADD_PILL, body)

    async def activate(self, body: Any = None) -> Any:
        """DANGEROUS — applies unfinished config to live slots."""
        return await self._p(endpoints.USER_CONFIG_ACTIVATE, body)

    async def d2d_pill(self) -> Any:
        return await self._p(endpoints.USER_CONFIG_D2D_PILL)

    async def d2d_pin(self, body: Any = None) -> Any:
        return await self._p(endpoints.USER_CONFIG_D2D_PIN, body)

    async def pill_stats(self) -> Any:
        return await self._p(endpoints.PILL_STATS)

    async def pills_by_schedules(self) -> Any:
        return await self._g(endpoints.PILLS_BY_SCHEDULES)

    async def taken_slots(self) -> Any:
        return await self._g(endpoints.TAKEN_SLOTS)

    async def pills_for_refill(self) -> Any:
        return await self._g(endpoints.PILLS_FOR_REFILL)

    async def pill_images_edit(self, body: Any = None) -> Any:
        return await self._p(endpoints.PILL_IMAGES_EDIT, body)

    async def set_parental_lock(self, body: Any) -> Any:
        return await self._p(endpoints.SET_PARENTAL_LOCK, body)

    async def pill_properties_read(self) -> Any:
        return await self._g(endpoints.PILL_PROPERTIES_READ)

    async def pill_remaining_days(self) -> Any:
        return await self._g(endpoints.PILL_REMAINING_DAYS)

    async def pill_set_properties(self, body: Any) -> Any:
        return await self._p(endpoints.PILL_SET_PROPERTIES, body)

    async def share_med_list_pdf(self) -> Any:
        return await self._g(endpoints.SHARE_MED_LIST_PDF)

    async def pill_slots_out_to_in(self, body: Any = None) -> Any:
        return await self._p(endpoints.PILL_SLOTS_OUT_TO_IN, body)

    async def pill_slots_in_to_out(self, body: Any = None) -> Any:
        return await self._p(endpoints.PILL_SLOTS_IN_TO_OUT, body)


class ScheduleAPI(_API):
    """Operations for schedule endpoints."""

    def d2d_schedule(self, body: Any = None) -> Any:
        return self._p(endpoints.USER_CONFIG_D2D_SCHEDULE, body if body is not None else {})

    def single_d2d_schedule(self, body: Any = None) -> Any:
        return self._p(endpoints.USER_CONFIG_SINGLE_D2D_SCHEDULE, body if body is not None else {})

    def safe_modify_schedule_time(self, body: Any) -> Any:
        return self._patch(endpoints.SAFE_MODIFY_SCHEDULE_TIME, body)

    def modify_schedule_time(self, body: Any) -> Any:
        return self._patch(endpoints.MODIFY_SCHEDULE_TIME, body)

    def vacation_get(self) -> Any:
        return self._g(endpoints.VACATION_GET_CONFIG)

    def vacation_set(self, body: Any) -> Any:
        """DANGEROUS — can alter real dosing windows."""
        return self._p(endpoints.VACATION_SET_CONFIG, body)

    def vacation_timezone(self, body: Any) -> Any:
        return self._p(endpoints.VACATION_SET_TIMEZONE, body)

    def vacation_download(self) -> Any:
        return self._g(endpoints.VACATION_DOWNLOAD_SCHEDULES)

    def set_adherence(self, body: Any) -> Any:
        """DANGEROUS — marks adherence on real doses."""
        return self._p(endpoints.SET_ADHERENCE, body)

    def report_adherence(self, body: Any) -> Any:
        """DANGEROUS — marks adherence on real doses."""
        return self._p(endpoints.REPORT_ADHERENCE, body)

    def report_multiple_adherence(self, body: Any) -> Any:
        """DANGEROUS — marks adherence on real doses."""
        return self._p(endpoints.REPORT_MULTIPLE_ADHERENCE, body)


class AsyncScheduleAPI(_AsyncAPI):
    """Async operations for schedule endpoints."""

    async def d2d_schedule(self, body: Any = None) -> Any:
        return await self._p(endpoints.USER_CONFIG_D2D_SCHEDULE, body if body is not None else {})

    async def single_d2d_schedule(self, body: Any = None) -> Any:
        return await self._p(
            endpoints.USER_CONFIG_SINGLE_D2D_SCHEDULE, body if body is not None else {}
        )

    async def safe_modify_schedule_time(self, body: Any) -> Any:
        return await self._patch(endpoints.SAFE_MODIFY_SCHEDULE_TIME, body)

    async def modify_schedule_time(self, body: Any) -> Any:
        return await self._patch(endpoints.MODIFY_SCHEDULE_TIME, body)

    async def vacation_get(self) -> Any:
        return await self._g(endpoints.VACATION_GET_CONFIG)

    async def vacation_set(self, body: Any) -> Any:
        """DANGEROUS — can alter real dosing windows."""
        return await self._p(endpoints.VACATION_SET_CONFIG, body)

    async def vacation_timezone(self, body: Any) -> Any:
        return await self._p(endpoints.VACATION_SET_TIMEZONE, body)

    async def vacation_download(self) -> Any:
        return await self._g(endpoints.VACATION_DOWNLOAD_SCHEDULES)

    async def set_adherence(self, body: Any) -> Any:
        """DANGEROUS — marks adherence on real doses."""
        return await self._p(endpoints.SET_ADHERENCE, body)

    async def report_adherence(self, body: Any) -> Any:
        """DANGEROUS — marks adherence on real doses."""
        return await self._p(endpoints.REPORT_ADHERENCE, body)

    async def report_multiple_adherence(self, body: Any) -> Any:
        """DANGEROUS — marks adherence on real doses."""
        return await self._p(endpoints.REPORT_MULTIPLE_ADHERENCE, body)


class CaregiverAPI(_API):
    """Operations for caregiver endpoints."""

    def patient_list(self) -> Any:
        return self._g(endpoints.CAREGIVER_PATIENT_LIST)

    def get_caregivers(self) -> Any:
        return self._g(endpoints.GET_CAREGIVERS)

    def invite(self, body: Any) -> Any:
        """DANGEROUS — sends invites."""
        return self._p(endpoints.INVITE_CAREGIVER, body)

    def invite_many(self, body: Any) -> Any:
        """DANGEROUS — sends invites."""
        return self._p(endpoints.INVITE_CAREGIVERS, body)

    def invite_owner(self, body: Any) -> Any:
        """DANGEROUS — sends invites."""
        return self._p(endpoints.INVITE_OWNER, body)

    def switch_to_admin(self, body: Any = None) -> Any:
        return self._p(endpoints.SWITCH_TO_ADMIN, body)

    def relationships(self) -> Any:
        return self._g(endpoints.USER_RELATIONSHIPS)

    def resend_health_connect_invite(self, body: Any = None) -> Any:
        return self._p(endpoints.RESEND_HEALTH_CONNECT_INVITE, body)


class AsyncCaregiverAPI(_AsyncAPI):
    """Async operations for caregiver endpoints."""

    async def patient_list(self) -> Any:
        return await self._g(endpoints.CAREGIVER_PATIENT_LIST)

    async def get_caregivers(self) -> Any:
        return await self._g(endpoints.GET_CAREGIVERS)

    async def invite(self, body: Any) -> Any:
        """DANGEROUS — sends invites."""
        return await self._p(endpoints.INVITE_CAREGIVER, body)

    async def invite_many(self, body: Any) -> Any:
        """DANGEROUS — sends invites."""
        return await self._p(endpoints.INVITE_CAREGIVERS, body)

    async def invite_owner(self, body: Any) -> Any:
        """DANGEROUS — sends invites."""
        return await self._p(endpoints.INVITE_OWNER, body)

    async def switch_to_admin(self, body: Any = None) -> Any:
        return await self._p(endpoints.SWITCH_TO_ADMIN, body)

    async def relationships(self) -> Any:
        return await self._g(endpoints.USER_RELATIONSHIPS)

    async def resend_health_connect_invite(self, body: Any = None) -> Any:
        return await self._p(endpoints.RESEND_HEALTH_CONNECT_INVITE, body)


class InsightsAPI(_API):
    """Operations for insights endpoints."""

    def milestones(self) -> Any:
        return self._g(endpoints.INSIGHTS_MILESTONES)

    def insights_list(self, *, date: str, period: str = "weekly") -> Any:
        return self._g(endpoints.INSIGHTS_LIST, params={"date": date, "period": period})

    def report_useful(self, body: Any) -> Any:
        return self._p(endpoints.INSIGHTS_REPORT_USEFUL, body)

    def journal(self) -> Any:
        return self._g(endpoints.JOURNAL)

    def journal_preference(self) -> Any:
        return self._g(endpoints.JOURNAL_PREFERENCE)

    def stats(self, *, date: str, view: str = "overview", mode: str = "weekly") -> Any:
        return self._g(endpoints.STATS, params={"date": date, "view": view, "mode": mode})

    def survey(self) -> Any:
        return self._g(endpoints.SURVEY)

    def referral_count(self) -> Any:
        return self._g(endpoints.REFERRAL_COUNT)

    def teammate_nudge(self) -> Any:
        return self._g(endpoints.TEAMMATE_NUDGE)


class AsyncInsightsAPI(_AsyncAPI):
    """Async operations for insights endpoints."""

    async def milestones(self) -> Any:
        return await self._g(endpoints.INSIGHTS_MILESTONES)

    async def insights_list(self, *, date: str, period: str = "weekly") -> Any:
        return await self._g(endpoints.INSIGHTS_LIST, params={"date": date, "period": period})

    async def report_useful(self, body: Any) -> Any:
        return await self._p(endpoints.INSIGHTS_REPORT_USEFUL, body)

    async def journal(self) -> Any:
        return await self._g(endpoints.JOURNAL)

    async def journal_preference(self) -> Any:
        return await self._g(endpoints.JOURNAL_PREFERENCE)

    async def stats(self, *, date: str, view: str = "overview", mode: str = "weekly") -> Any:
        return await self._g(endpoints.STATS, params={"date": date, "view": view, "mode": mode})

    async def survey(self) -> Any:
        return await self._g(endpoints.SURVEY)

    async def referral_count(self) -> Any:
        return await self._g(endpoints.REFERRAL_COUNT)

    async def teammate_nudge(self) -> Any:
        return await self._g(endpoints.TEAMMATE_NUDGE)


class SettingsAPI(_API):
    """Operations for settings endpoints."""

    def safety_read(self) -> Any:
        return self._g(endpoints.SAFETY_READ)

    def safety_set(self, body: Any) -> Any:
        return self._p(endpoints.SAFETY_SET, body)

    def notification_prefs(self) -> Any:
        return self._g(endpoints.NOTIFICATION_PREFS)

    def set_hero_alert_prefs(self, body: Any) -> Any:
        return self._p(endpoints.SET_HERO_ALERT_PREFS, body)

    def owner_push_prefs(self) -> Any:
        return self._g(endpoints.OWNER_PUSH_PREFS)

    def set_refill_prompt(self, body: Any) -> Any:
        return self._p(endpoints.SET_REFILL_PROMPT, body)

    def set_15_min_alert_channel(self, body: Any) -> Any:
        return self._p(endpoints.SET_15_MIN_ALERT_CHANNEL, body)

    def register_endpoint(self, body: Any) -> Any:
        return self._p(endpoints.REGISTER_ENDPOINT, body)

    def unregister_endpoints(self, body: Any = None) -> Any:
        return self._p(endpoints.UNREGISTER_ENDPOINTS, body)

    def intercom_hash(self) -> Any:
        return self._g(endpoints.INTERCOM_HASH)

    def intercom_ticket(self, body: Any) -> Any:
        return self._p(endpoints.INTERCOM_CREATE_TICKET, body)

    def select_provider(self, body: Any = None) -> Any:
        return self._p(endpoints.SELECT_PROVIDER, body)


class AsyncSettingsAPI(_AsyncAPI):
    """Async operations for settings endpoints."""

    async def safety_read(self) -> Any:
        return await self._g(endpoints.SAFETY_READ)

    async def safety_set(self, body: Any) -> Any:
        return await self._p(endpoints.SAFETY_SET, body)

    async def notification_prefs(self) -> Any:
        return await self._g(endpoints.NOTIFICATION_PREFS)

    async def set_hero_alert_prefs(self, body: Any) -> Any:
        return await self._p(endpoints.SET_HERO_ALERT_PREFS, body)

    async def owner_push_prefs(self) -> Any:
        return await self._g(endpoints.OWNER_PUSH_PREFS)

    async def set_refill_prompt(self, body: Any) -> Any:
        return await self._p(endpoints.SET_REFILL_PROMPT, body)

    async def set_15_min_alert_channel(self, body: Any) -> Any:
        return await self._p(endpoints.SET_15_MIN_ALERT_CHANNEL, body)

    async def register_endpoint(self, body: Any) -> Any:
        return await self._p(endpoints.REGISTER_ENDPOINT, body)

    async def unregister_endpoints(self, body: Any = None) -> Any:
        return await self._p(endpoints.UNREGISTER_ENDPOINTS, body)

    async def intercom_hash(self) -> Any:
        return await self._g(endpoints.INTERCOM_HASH)

    async def intercom_ticket(self, body: Any) -> Any:
        return await self._p(endpoints.INTERCOM_CREATE_TICKET, body)

    async def select_provider(self, body: Any = None) -> Any:
        return await self._p(endpoints.SELECT_PROVIDER, body)


class OnboardingAPI(_API):
    """Operations for onboarding endpoints."""

    def register(self, body: Any) -> Any:
        return self._p(endpoints.REGISTER, body)

    def check_email_exists(self, body: Any) -> Any:
        return self._p(endpoints.FRE_CHECK_EMAIL, body)

    def confirm_email(self, body: Any) -> Any:
        return self._p(endpoints.FRE_CONFIRM_EMAIL, body)

    def send_confirmation_email(self, body: Any) -> Any:
        return self._p(endpoints.FRE_SEND_CONFIRMATION_EMAIL, body)

    def check_membership_and_pair(self) -> Any:
        return self._p(endpoints.FRE_CHECK_MEMBERSHIP_AND_PAIR)

    def check_primary_user_details(self) -> Any:
        return self._p(endpoints.FRE_CHECK_PRIMARY_USER_DETAILS)

    def pending_setup_actions(self) -> Any:
        return self._g(endpoints.FRE_PENDING_SETUP_ACTIONS)

    def pending_setup_actions_v4(self) -> Any:
        return self._g(endpoints.FRE_V4_PENDING_SETUP_ACTIONS)

    def change_email_and_resend(self, body: Any) -> Any:
        return self._p(endpoints.FRE_CHANGE_EMAIL_RESEND, body)

    def change_primary_user_invitation_email(self, body: Any) -> Any:
        return self._p(endpoints.FRE_CHANGE_PRIMARY_INVITE_EMAIL, body)

    def register_as_admin_caregiver(self, body: Any) -> Any:
        return self._p(endpoints.FRE_REGISTER_ADMIN_CAREGIVER, body)

    def register_as_invited_caregiver(self, body: Any) -> Any:
        return self._p(endpoints.FRE_REGISTER_INVITED_CAREGIVER, body)

    def register_as_invited_primary_user(self, body: Any) -> Any:
        return self._p(endpoints.FRE_REGISTER_INVITED_PRIMARY, body)

    def register_as_primary_user(self, body: Any) -> Any:
        return self._p(endpoints.FRE_REGISTER_PRIMARY, body)

    def pill_acceptance_recommendation(self) -> Any:
        return self._g(endpoints.FRE_PILL_ACCEPTANCE_REC)

    def setup_for_myself(self) -> Any:
        return self._p(endpoints.SETUP_NEW_HERO_FOR_MYSELF)

    def setup_for_loved_one(self) -> Any:
        return self._p(endpoints.SETUP_NEW_HERO_FOR_LOVED_ONE)

    def setup_pairing_intent(self) -> Any:
        return self._p(endpoints.SETUP_NEW_HERO_PAIRING_INTENT)

    def setup_as_other_primary_user(self, body: Any = None) -> Any:
        return self._p(endpoints.SETUP_AS_OTHER_PRIMARY, body)

    def fre_v4_create_users(self, body: Any) -> Any:
        return self._p(endpoints.FRE_V4_CREATE_USERS, body)

    def fre_v4_create_fre_config(self, body: Any = None) -> Any:
        return self._p(endpoints.FRE_V4_CREATE_FRE_CONFIG, body)

    def fre_v4_verification_email_send(self, body: Any = None) -> Any:
        return self._p(endpoints.FRE_V4_VERIFICATION_EMAIL_SEND, body)

    def fre_v4_verification_email_verify(self, body: Any) -> Any:
        return self._p(endpoints.FRE_V4_VERIFICATION_EMAIL_VERIFY, body)

    def fre_v4_confirm_email(self, body: Any) -> Any:
        return self._p(endpoints.FRE_V4_CONFIRM_EMAIL, body)

    def fre_v4_send_confirmation_email(self, body: Any = None) -> Any:
        return self._p(endpoints.FRE_V4_SEND_CONFIRMATION_EMAIL, body)

    def fre_v4_check_email_confirmed(self) -> Any:
        return self._g(endpoints.FRE_V4_CHECK_EMAIL_CONFIRMED)

    def fre_v4_check_membership_registered(self) -> Any:
        return self._p(endpoints.FRE_V4_CHECK_MEMBERSHIP_REG)

    def fre_v4_check_membership_unregistered(self) -> Any:
        return self._p(endpoints.FRE_V4_CHECK_MEMBERSHIP_UNREG)

    def fre_v4_check_primary_user_email_exists(self, body: Any = None) -> Any:
        return self._p(endpoints.FRE_V4_CHECK_PRIMARY_EMAIL_EXISTS, body)

    def fre_v4_caregiver_add_primary_user(self, body: Any) -> Any:
        return self._p(endpoints.FRE_V4_CAREGIVER_ADD_PRIMARY, body)

    def fre_v4_caregiver_register_as_admin(self, body: Any) -> Any:
        return self._p(endpoints.FRE_V4_CAREGIVER_REGISTER_ADMIN, body)

    def fre_v4_primary_register_as_admin(self, body: Any) -> Any:
        return self._p(endpoints.FRE_V4_PRIMARY_REGISTER_ADMIN, body)

    def fre_v4_primary_register_as_read_only(self, body: Any) -> Any:
        return self._p(endpoints.FRE_V4_PRIMARY_REGISTER_READ_ONLY, body)


class AsyncOnboardingAPI(_AsyncAPI):
    """Async operations for onboarding endpoints."""

    async def register(self, body: Any) -> Any:
        return await self._p(endpoints.REGISTER, body)

    async def check_email_exists(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_CHECK_EMAIL, body)

    async def confirm_email(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_CONFIRM_EMAIL, body)

    async def send_confirmation_email(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_SEND_CONFIRMATION_EMAIL, body)

    async def check_membership_and_pair(self) -> Any:
        return await self._p(endpoints.FRE_CHECK_MEMBERSHIP_AND_PAIR)

    async def check_primary_user_details(self) -> Any:
        return await self._p(endpoints.FRE_CHECK_PRIMARY_USER_DETAILS)

    async def pending_setup_actions(self) -> Any:
        return await self._g(endpoints.FRE_PENDING_SETUP_ACTIONS)

    async def pending_setup_actions_v4(self) -> Any:
        return await self._g(endpoints.FRE_V4_PENDING_SETUP_ACTIONS)

    async def change_email_and_resend(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_CHANGE_EMAIL_RESEND, body)

    async def change_primary_user_invitation_email(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_CHANGE_PRIMARY_INVITE_EMAIL, body)

    async def register_as_admin_caregiver(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_REGISTER_ADMIN_CAREGIVER, body)

    async def register_as_invited_caregiver(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_REGISTER_INVITED_CAREGIVER, body)

    async def register_as_invited_primary_user(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_REGISTER_INVITED_PRIMARY, body)

    async def register_as_primary_user(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_REGISTER_PRIMARY, body)

    async def pill_acceptance_recommendation(self) -> Any:
        return await self._g(endpoints.FRE_PILL_ACCEPTANCE_REC)

    async def setup_for_myself(self) -> Any:
        return await self._p(endpoints.SETUP_NEW_HERO_FOR_MYSELF)

    async def setup_for_loved_one(self) -> Any:
        return await self._p(endpoints.SETUP_NEW_HERO_FOR_LOVED_ONE)

    async def setup_pairing_intent(self) -> Any:
        return await self._p(endpoints.SETUP_NEW_HERO_PAIRING_INTENT)

    async def setup_as_other_primary_user(self, body: Any = None) -> Any:
        return await self._p(endpoints.SETUP_AS_OTHER_PRIMARY, body)

    async def fre_v4_create_users(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_V4_CREATE_USERS, body)

    async def fre_v4_create_fre_config(self, body: Any = None) -> Any:
        return await self._p(endpoints.FRE_V4_CREATE_FRE_CONFIG, body)

    async def fre_v4_verification_email_send(self, body: Any = None) -> Any:
        return await self._p(endpoints.FRE_V4_VERIFICATION_EMAIL_SEND, body)

    async def fre_v4_verification_email_verify(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_V4_VERIFICATION_EMAIL_VERIFY, body)

    async def fre_v4_confirm_email(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_V4_CONFIRM_EMAIL, body)

    async def fre_v4_send_confirmation_email(self, body: Any = None) -> Any:
        return await self._p(endpoints.FRE_V4_SEND_CONFIRMATION_EMAIL, body)

    async def fre_v4_check_email_confirmed(self) -> Any:
        return await self._g(endpoints.FRE_V4_CHECK_EMAIL_CONFIRMED)

    async def fre_v4_check_membership_registered(self) -> Any:
        return await self._p(endpoints.FRE_V4_CHECK_MEMBERSHIP_REG)

    async def fre_v4_check_membership_unregistered(self) -> Any:
        return await self._p(endpoints.FRE_V4_CHECK_MEMBERSHIP_UNREG)

    async def fre_v4_check_primary_user_email_exists(self, body: Any = None) -> Any:
        return await self._p(endpoints.FRE_V4_CHECK_PRIMARY_EMAIL_EXISTS, body)

    async def fre_v4_caregiver_add_primary_user(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_V4_CAREGIVER_ADD_PRIMARY, body)

    async def fre_v4_caregiver_register_as_admin(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_V4_CAREGIVER_REGISTER_ADMIN, body)

    async def fre_v4_primary_register_as_admin(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_V4_PRIMARY_REGISTER_ADMIN, body)

    async def fre_v4_primary_register_as_read_only(self, body: Any) -> Any:
        return await self._p(endpoints.FRE_V4_PRIMARY_REGISTER_READ_ONLY, body)


class RawAPI(_API):
    """Raw endpoint call helper (sync)."""

    def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        use_rtm: bool = False,
        params: dict[str, Any] | None = None,
    ) -> Any:
        base = self._c.rtm_url if use_rtm else self._c.api_url
        if method.upper() == "GET":
            return self._c.get_json(path, base=base, params=params)
        r = self._c.request(method.upper(), path, base=base, json=body, params=params)
        self._c._raise(r)
        return r.json() if r.content else None


class AsyncRawAPI(_AsyncAPI):
    """Raw endpoint call helper (async)."""

    async def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        use_rtm: bool = False,
        params: dict[str, Any] | None = None,
    ) -> Any:
        base = self._c.rtm_url if use_rtm else self._c.api_url
        return await self._c.request_json(
            method.upper(),
            path,
            base=base,
            json_body=body if method.upper() != "GET" else None,
            params=params,
        )
