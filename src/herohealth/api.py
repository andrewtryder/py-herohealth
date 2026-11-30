"""Experimental wrappers over Hero `/frontend/*` paths.

Extracted endpoint names are research leads, not verified protocol contracts.
Mutating helpers remain available but are safety-sensitive — prefer
snapshot → restore for live experiments (see scripts/reversible_lab.py).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .client import HeroClient


class _API:
    def __init__(self, client: "HeroClient") -> None:
        self._c = client

    def _g(self, path: str, **kw: Any) -> Any:
        return self._c.get_json(path, **kw)

    def _p(self, path: str, body: Any = None, **kw: Any) -> Any:
        return self._c.post_json(path, body, **kw)

    def _patch(self, path: str, body: Any = None, **kw: Any) -> Any:
        return self._c.patch_json(path, body, **kw)


class UserAPI(_API):
    """Operations for user endpoints.

    Service response schemas are not verified and may change. Mutating
    operations can affect a live account or device.
    """

    def status(self, *, account_id: str | None = None) -> Any:
        """Call the status endpoint and return its response."""
        return self._g("/frontend/user-status/", account_id=account_id)

    def details(self) -> Any:
        """Call the details endpoint and return its response."""
        return self._g("/frontend/user-details/")

    def details_v4(self) -> Any:
        """Call the details v4 endpoint and return its response."""
        return self._g("/frontend/v4/user-details/")

    def flags(self) -> Any:
        """Call the flags endpoint and return its response."""
        return self._g("/frontend/user-flags/")

    def tokens(self) -> Any:
        """Call the tokens endpoint and return its response."""
        return self._p("/frontend/get-user-tokens/")

    def session_start(self) -> Any:
        """Call the session start endpoint and return its response."""
        return self._p("/frontend/session-start/")

    def logout(self) -> Any:
        """Call the logout endpoint and return its response."""
        return self._p("/frontend/logout/")

    def acceptance(self) -> Any:
        """Call the acceptance endpoint and return its response."""
        return self._g("/frontend/user-acceptance/")

    def owner_details(self) -> Any:
        """Call the owner details endpoint and return its response."""
        return self._g("/frontend/owner-details/")

    def set_email(self, body: Any) -> Any:
        """Call the set email endpoint and return its response."""
        return self._p("/frontend/set-email/", body)

    def set_mobile(self, body: Any) -> Any:
        """Call the set mobile endpoint and return its response."""
        return self._p("/frontend/set-mobile/", body)

    def set_name(self, body: Any) -> Any:
        """Call the set name endpoint and return its response."""
        return self._p("/frontend/set-first-last-name/", body)

    def set_password(self, body: Any) -> Any:
        """DANGEROUS — never call against a live account from automation."""
        return self._p("/frontend/set-new-pass/", body)

    def set_flag(self, body: Any) -> Any:
        """Call the set flag endpoint and return its response."""
        return self._p("/frontend/set-user-flag/", body)

    def signature(self) -> Any:
        """Call the signature endpoint and return its response."""
        return self._g("/frontend/signature/")

    def insurance(self) -> Any:
        """Call the insurance endpoint and return its response."""
        return self._g("/frontend/insurance/")

    def resend_activation_code(self, body: Any = None) -> Any:
        """Call the resend activation code endpoint and return its response."""
        return self._p("/frontend/resend-activation-code/", body)


class HomeAPI(_API):
    """Operations for home endpoints.

    Service response schemas are not verified and may change. Mutating
    operations can affect a live account or device.
    """

    def doses(self) -> Any:
        """Call the doses endpoint and return its response."""
        return self._g("/frontend/home-screen-doses/")

    def events(self) -> Any:
        """Call the events endpoint and return its response."""
        return self._g("/frontend/get-home-screen-events/")

    def viewed_interactions(self) -> Any:
        """Call the viewed interactions endpoint and return its response."""
        return self._g("/frontend/viewed-home-screen-drug-interactions/")


class DeviceAPI(_API):
    """Operations for device endpoints.

    Service response schemas are not verified and may change. Mutating
    operations can affect a live account or device.
    """

    def last_d2d_config(self) -> Any:
        """Call the last d2d config endpoint and return its response."""
        return self._g("/frontend/last-d2d-config/")

    def check_offline(self) -> Any:
        """Call the check offline endpoint and return its response."""
        return self._g("/frontend/check-hero-offline/")

    def check_app_version(self) -> Any:
        """Call the check app version endpoint and return its response."""
        return self._g("/frontend/check-app-version/", auth=False, account_id="")

    def set_d2d_config(self, body: Any) -> Any:
        """DANGEROUS without snapshot restore — can change live device config."""
        return self._p("/frontend/set-d2d-config/", body)

    def set_app_based_dispense(self, body: Any) -> Any:
        """DANGEROUS — changes dispense behavior."""
        return self._p("/frontend/set-app-based-dispense/", body)

    def pair_by_pin(self, body: Any) -> Any:
        """DANGEROUS — pairing mutation."""
        return self._p("/frontend/pair-by-pin/", body)

    def safe_pair_by_pin(self, body: Any) -> Any:
        """DANGEROUS — pairing mutation."""
        return self._p("/frontend/safe-pair-by-pin/", body)

    def reconnect(self) -> Any:
        """Call the reconnect endpoint and return its response."""
        return self._p("/frontend/reconnect/")

    def init_data_transfer(self) -> Any:
        """Call the init data transfer endpoint and return its response."""
        return self._p("/frontend/init-data-transfer/")

    def fw_supported_features(self) -> Any:
        """Call the fw supported features endpoint and return its response."""
        return self._g("/frontend/fw-supported-features/")

    def unpaired_devices(self) -> Any:
        """Call the unpaired devices endpoint and return its response."""
        return self._g("/frontend/fre/v4/unpaired-devices/")

    def device_status_check(self) -> Any:
        """Call the device status check endpoint and return its response."""
        return self._p("/frontend/fre/v4/device-status-check/")

    def pairing_intent(self) -> Any:
        """Call the pairing intent endpoint and return its response."""
        return self._p("/frontend/fre/v4/pairing-intent/")

    def fre_pairing_intent(self) -> Any:
        """Call the fre pairing intent endpoint and return its response."""
        return self._p("/frontend/fre/pairing-intent/")

    def device_user_relation(self) -> Any:
        """Call the device user relation endpoint and return its response."""
        return self._p("/frontend/fre/v4/device-user-relation/")

    def notification_response(self, body: Any = None) -> Any:
        """Call the notification response endpoint and return its response."""
        return self._p("/frontend/notification-response/", body)


class MedicationAPI(_API):
    """Operations for medication endpoints.

    Service response schemas are not verified and may change. Mutating
    operations can affect a live account or device.
    """

    def config_current(self) -> Any:
        """Call the config current endpoint and return its response."""
        return self._g("/frontend/user-config-current/")

    def config_unfinished(self) -> Any:
        """Call the config unfinished endpoint and return its response."""
        return self._g("/frontend/user-config-get-unfinished/")

    def add_pill(self, body: Any) -> Any:
        """Prefer unfinished draft only; do not activate without restore proof."""
        return self._p("/frontend/user-config-add-pill/", body)

    def activate(self, body: Any = None) -> Any:
        """DANGEROUS — applies unfinished config to live slots."""
        return self._p("/frontend/user-config-activate/", body)

    def d2d_pill(self) -> Any:
        """Call the d2d pill endpoint and return its response."""
        return self._p("/frontend/user-config-d2d-pill/")

    def d2d_pin(self, body: Any = None) -> Any:
        """Call the d2d pin endpoint and return its response."""
        return self._p("/frontend/user-config-d2d-pin/", body)

    def pill_stats(self) -> Any:
        """Call the pill stats endpoint and return its response."""
        return self._p("/frontend/pill-stats/")

    def pills_by_schedules(self) -> Any:
        """Call the pills by schedules endpoint and return its response."""
        return self._g("/frontend/pills-by-schedules/")

    def taken_slots(self) -> Any:
        """Call the taken slots endpoint and return its response."""
        return self._g("/frontend/get-taken-slots/")

    def pills_for_refill(self) -> Any:
        """Call the pills for refill endpoint and return its response."""
        return self._g("/frontend/get-pills-for-refill-from-config/")

    def pill_images_edit(self, body: Any = None) -> Any:
        """Call the pill images edit endpoint and return its response."""
        return self._p("/frontend/pill-images-edit/", body)

    def set_parental_lock(self, body: Any) -> Any:
        """Call the set parental lock endpoint and return its response."""
        return self._p("/frontend/user-config-set-parental-lock/", body)

    def pill_properties_read(self) -> Any:
        """Call the pill properties read endpoint and return its response."""
        return self._g("/frontend/pill-properties-read/")

    def pill_remaining_days(self) -> Any:
        """Call the pill remaining days endpoint and return its response."""
        return self._g("/frontend/pill-properties-read/pill-remaining-days/")

    def pill_set_properties(self, body: Any) -> Any:
        """Call the pill set properties endpoint and return its response."""
        return self._p("/frontend/pill-set-properties/", body)

    def share_med_list_pdf(self) -> Any:
        """Call the share med list pdf endpoint and return its response."""
        return self._g("/frontend/share-med-list-pdf-lib/")

    def pill_slots_out_to_in(self, body: Any = None) -> Any:
        """Call the pill slots out to in endpoint and return its response."""
        return self._p("/frontend/fre/v4/pill-slots/out-to-in/", body)

    def pill_slots_in_to_out(self, body: Any = None) -> Any:
        """Call the pill slots in to out endpoint and return its response."""
        return self._p("/frontend/fre/v4/pill-slots/in-to-out/", body)


class ScheduleAPI(_API):
    """Operations for schedule endpoints.

    Service response schemas are not verified and may change. Mutating
    operations can affect a live account or device.
    """

    def d2d_schedule(self, body: Any = None) -> Any:
        # Live probe: bare GET/POST both 405 — body/params required by app.
        """Call the d2d schedule endpoint and return its response."""
        return self._p("/frontend/user-config-d2d-schedule/", body if body is not None else {})

    def single_d2d_schedule(self, body: Any = None) -> Any:
        """Call the single d2d schedule endpoint and return its response."""
        return self._p(
            "/frontend/user-config-single-d2d-schedule/", body if body is not None else {}
        )

    def safe_modify_schedule_time(self, body: Any) -> Any:
        """PATCH body: ``old_time``, ``new_time``, ``dow`` (comma string).

        Live-confirmed. Reversible by swapping old/new. May return
        ``pending_structural_changes_exist`` until prior change settles —
        wait briefly and retry restore.
        """
        return self._patch("/frontend/user-config-d2d-safe-modify-schedule-time/", body)

    def modify_schedule_time(self, body: Any) -> Any:
        """Prefer safe_modify_schedule_time when available."""
        return self._patch("/frontend/user-config-d2d-modify-schedule-time/", body)

    def vacation_get(self) -> Any:
        """Call the vacation get endpoint and return its response."""
        return self._g("/frontend/vacation-get-config/")

    def vacation_set(self, body: Any) -> Any:
        """DANGEROUS — can alter real dosing windows."""
        return self._p("/frontend/vacation-set-config/", body)

    def vacation_timezone(self, body: Any) -> Any:
        """Call the vacation timezone endpoint and return its response."""
        return self._p("/frontend/vacation-set-timezone/", body)

    def vacation_download(self) -> Any:
        """Call the vacation download endpoint and return its response."""
        return self._g("/frontend/vacation-download-schedules/")

    def set_adherence(self, body: Any) -> Any:
        """DANGEROUS — marks adherence on real doses."""
        return self._p("/frontend/set-adherence/", body)

    def report_adherence(self, body: Any) -> Any:
        """DANGEROUS — marks adherence on real doses."""
        return self._p("/frontend/report-adherence/", body)

    def report_multiple_adherence(self, body: Any) -> Any:
        """DANGEROUS — marks adherence on real doses."""
        return self._p("/frontend/report-multiple-adherence/", body)


class CaregiverAPI(_API):
    """Operations for caregiver endpoints.

    Service response schemas are not verified and may change. Mutating
    operations can affect a live account or device.
    """

    def patient_list(self) -> Any:
        """Call the patient list endpoint and return its response."""
        return self._g("/frontend/caregiver-patient-list/")

    def get_caregivers(self) -> Any:
        """Call the get caregivers endpoint and return its response."""
        return self._g("/frontend/get-caregivers/")

    def invite(self, body: Any) -> Any:
        """DANGEROUS — sends invites."""
        return self._p("/frontend/invite-caregiver/", body)

    def invite_many(self, body: Any) -> Any:
        """DANGEROUS — sends invites."""
        return self._p("/frontend/invite-caregivers/", body)

    def invite_owner(self, body: Any) -> Any:
        """DANGEROUS — sends invites."""
        return self._p("/frontend/invite-owner/", body)

    def switch_to_admin(self, body: Any = None) -> Any:
        """Call the switch to admin endpoint and return its response."""
        return self._p("/frontend/switch-to-admin-caregiver/", body)

    def relationships(self) -> Any:
        """Call the relationships endpoint and return its response."""
        return self._g("/frontend/fre/user-relationships/")

    def resend_health_connect_invite(self, body: Any = None) -> Any:
        """Call the resend health connect invite endpoint and return its response."""
        return self._p("/frontend/resend-health-connect-invite/", body)


class InsightsAPI(_API):
    """Operations for insights endpoints.

    Service response schemas are not verified and may change. Mutating
    operations can affect a live account or device.
    """

    def milestones(self) -> Any:
        """Call the milestones endpoint and return its response."""
        return self._g("/frontend/insights/milestones-list/")

    def insights_list(self, *, date: str, period: str = "weekly") -> Any:
        """Call the insights list endpoint and return its response."""
        return self._g(
            "/frontend/insights/insights-list/",
            params={"date": date, "period": period},
        )

    def report_useful(self, body: Any) -> Any:
        """Call the report useful endpoint and return its response."""
        return self._p("/frontend/insights/report-useful/", body)

    def journal(self) -> Any:
        """Call the journal endpoint and return its response."""
        return self._g("/frontend/journal/")

    def journal_preference(self) -> Any:
        """Call the journal preference endpoint and return its response."""
        return self._g("/frontend/journal-preference/")

    def stats(self, *, date: str, view: str = "overview", mode: str = "weekly") -> Any:
        """Call the stats endpoint and return its response."""
        return self._g(
            "/frontend/stats/",
            params={"date": date, "view": view, "mode": mode},
        )

    def survey(self) -> Any:
        """Call the survey endpoint and return its response."""
        return self._g("/frontend/survey/")

    def referral_count(self) -> Any:
        """Call the referral count endpoint and return its response."""
        return self._g("/frontend/referral-count/")

    def teammate_nudge(self) -> Any:
        """Call the teammate nudge endpoint and return its response."""
        return self._g("/frontend/about/teammate-nudge-blockpages/")


class SettingsAPI(_API):
    """Operations for settings endpoints.

    Service response schemas are not verified and may change. Mutating
    operations can affect a live account or device.
    """

    def safety_read(self) -> Any:
        """Call the safety read endpoint and return its response."""
        return self._g("/frontend/safety-settings-read/")

    def safety_set(self, body: Any) -> Any:
        """Call the safety set endpoint and return its response."""
        return self._p("/frontend/safety-settings-set/", body)

    def notification_prefs(self) -> Any:
        """Call the notification prefs endpoint and return its response."""
        return self._g("/frontend/get-notification-prefs/")

    def set_hero_alert_prefs(self, body: Any) -> Any:
        """Call the set hero alert prefs endpoint and return its response."""
        return self._p("/frontend/set-hero-alert-prefs/", body)

    def owner_push_prefs(self) -> Any:
        """Call the owner push prefs endpoint and return its response."""
        return self._g("/frontend/owner-push-notification-preferences/")

    def set_refill_prompt(self, body: Any) -> Any:
        """Call the set refill prompt endpoint and return its response."""
        return self._p("/frontend/set-refill-prompt/", body)

    def set_15_min_alert_channel(self, body: Any) -> Any:
        """Call the set 15 min alert channel endpoint and return its response."""
        return self._p("/frontend/set-15-mins-alert-channel/", body)

    def register_endpoint(self, body: Any) -> Any:
        """Call the register endpoint endpoint and return its response."""
        return self._p("/frontend/register-endpoint/", body)

    def unregister_endpoints(self, body: Any = None) -> Any:
        """Call the unregister endpoints endpoint and return its response."""
        return self._p("/frontend/unregister-endpoints/", body)

    def intercom_hash(self) -> Any:
        """Call the intercom hash endpoint and return its response."""
        return self._g("/frontend/intercom/hash/")

    def intercom_ticket(self, body: Any) -> Any:
        """Call the intercom ticket endpoint and return its response."""
        return self._p("/frontend/intercom/create-ticket/", body)

    def select_provider(self, body: Any = None) -> Any:
        """Call the select provider endpoint and return its response."""
        return self._p("/frontend/select-provider/changet/", body)


class OnboardingAPI(_API):
    """Operations for onboarding endpoints.

    Service response schemas are not verified and may change. Mutating
    operations can affect a live account or device.
    """

    def register(self, body: Any) -> Any:
        """Call the register endpoint and return its response."""
        return self._p("/frontend/register/", body)

    def check_email_exists(self, body: Any) -> Any:
        """Call the check email exists endpoint and return its response."""
        return self._p("/frontend/fre/check-email-exists/", body)

    def confirm_email(self, body: Any) -> Any:
        """Call the confirm email endpoint and return its response."""
        return self._p("/frontend/fre/confirm-email/", body)

    def send_confirmation_email(self, body: Any) -> Any:
        """Call the send confirmation email endpoint and return its response."""
        return self._p("/frontend/fre/send-confirmation-email/", body)

    def check_membership_and_pair(self) -> Any:
        """Call the check membership and pair endpoint and return its response."""
        return self._p("/frontend/fre/check-membership-and-pair/")

    def check_primary_user_details(self) -> Any:
        """Call the check primary user details endpoint and return its response."""
        return self._p("/frontend/fre/check-primary-user-details/")

    def pending_setup_actions(self) -> Any:
        """Call the pending setup actions endpoint and return its response."""
        return self._g("/frontend/fre/pending-setup-actions/")

    def pending_setup_actions_v4(self) -> Any:
        """Call the pending setup actions v4 endpoint and return its response."""
        return self._g("/frontend/fre/v4/pending-setup-actions/")

    def change_email_and_resend(self, body: Any) -> Any:
        """Call the change email and resend endpoint and return its response."""
        return self._p("/frontend/fre/change-email-and-resend-activation/", body)

    def change_primary_user_invitation_email(self, body: Any) -> Any:
        """Call the change primary user invitation email endpoint and return its response."""
        return self._p("/frontend/fre/change-primary-user-invitation-email/", body)

    def register_as_admin_caregiver(self, body: Any) -> Any:
        """Call the register as admin caregiver endpoint and return its response."""
        return self._p("/frontend/fre/register-as-admin-caregiver/", body)

    def register_as_invited_caregiver(self, body: Any) -> Any:
        """Call the register as invited caregiver endpoint and return its response."""
        return self._p("/frontend/fre/register-as-invited-caregiver/", body)

    def register_as_invited_primary_user(self, body: Any) -> Any:
        """Call the register as invited primary user endpoint and return its response."""
        return self._p("/frontend/fre/register-as-invited-primary-user/", body)

    def register_as_primary_user(self, body: Any) -> Any:
        """Call the register as primary user endpoint and return its response."""
        return self._p("/frontend/fre/register-as-primary-user/", body)

    def pill_acceptance_recommendation(self) -> Any:
        """Call the pill acceptance recommendation endpoint and return its response."""
        return self._g("/frontend/fre/pill-acceptance-recommendation/")

    def setup_for_myself(self) -> Any:
        """Call the setup for myself endpoint and return its response."""
        return self._p("/frontend/setup-new-hero/for-myself/")

    def setup_for_loved_one(self) -> Any:
        """Call the setup for loved one endpoint and return its response."""
        return self._p("/frontend/setup-new-hero/for-loved-one/")

    def setup_pairing_intent(self) -> Any:
        """Call the setup pairing intent endpoint and return its response."""
        return self._p("/frontend/setup-new-hero/pairing-intent/")

    def setup_as_other_primary_user(self, body: Any = None) -> Any:
        """Call the setup as other primary user endpoint and return its response."""
        return self._p("/frontend/primary-user/setup-as-other-primary-user/", body)

    def fre_v4_create_users(self, body: Any) -> Any:
        """Call the fre v4 create users endpoint and return its response."""
        return self._p("/frontend/fre/v4/onboarding/create-users/", body)

    def fre_v4_create_fre_config(self, body: Any = None) -> Any:
        """Call the fre v4 create fre config endpoint and return its response."""
        return self._p("/frontend/fre/v4/onboarding/create-fre-config/", body)

    def fre_v4_verification_email_send(self, body: Any = None) -> Any:
        """Call the fre v4 verification email send endpoint and return its response."""
        return self._p("/frontend/fre/v4/onboarding/verification-email-send/", body)

    def fre_v4_verification_email_verify(self, body: Any) -> Any:
        """Call the fre v4 verification email verify endpoint and return its response."""
        return self._p("/frontend/fre/v4/onboarding/verification-email-verify/", body)

    def fre_v4_confirm_email(self, body: Any) -> Any:
        """Call the fre v4 confirm email endpoint and return its response."""
        return self._p("/frontend/fre/v4/confirm-email/", body)

    def fre_v4_send_confirmation_email(self, body: Any = None) -> Any:
        """Call the fre v4 send confirmation email endpoint and return its response."""
        return self._p("/frontend/fre/v4/send-confirmation-email/", body)

    def fre_v4_check_email_confirmed(self) -> Any:
        """Call the fre v4 check email confirmed endpoint and return its response."""
        return self._g("/frontend/fre/v4/check-email-confirmed/")

    def fre_v4_check_membership_registered(self) -> Any:
        """Call the fre v4 check membership registered endpoint and return its response."""
        return self._p("/frontend/fre/v4/check-membership-for-registered-user/")

    def fre_v4_check_membership_unregistered(self) -> Any:
        """Call the fre v4 check membership unregistered endpoint and return its response."""
        return self._p("/frontend/fre/v4/check-membership-for-unregistered-user/")

    def fre_v4_check_primary_user_email_exists(self, body: Any = None) -> Any:
        """Call the fre v4 check primary user email exists endpoint and return its response."""
        return self._p("/frontend/fre/v4/check-primary-user-email-exists/", body)

    def fre_v4_caregiver_add_primary_user(self, body: Any) -> Any:
        """Call the fre v4 caregiver add primary user endpoint and return its response."""
        return self._p("/frontend/fre/v4/caregiver/add-primary-user/", body)

    def fre_v4_caregiver_register_as_admin(self, body: Any) -> Any:
        """Call the fre v4 caregiver register as admin endpoint and return its response."""
        return self._p("/frontend/fre/v4/caregiver/register-as-admin/", body)

    def fre_v4_primary_register_as_admin(self, body: Any) -> Any:
        """Call the fre v4 primary register as admin endpoint and return its response."""
        return self._p("/frontend/fre/v4/primary-user/register-as-admin/", body)

    def fre_v4_primary_register_as_read_only(self, body: Any) -> Any:
        """Call the fre v4 primary register as read only endpoint and return its response."""
        return self._p("/frontend/fre/v4/primary-user/register-as-read-only/", body)


class RawAPI(_API):
    """Operations for raw endpoints.

    Service response schemas are not verified and may change. Mutating
    operations can affect a live account or device.
    """

    def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        use_rtm: bool = False,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Call the call endpoint and return its response."""
        base = self._c.rtm_url if use_rtm else self._c.api_url
        if method.upper() == "GET":
            return self._c.get_json(path, base=base, params=params)
        r = self._c.request(method.upper(), path, base=base, json=body, params=params)
        self._c._raise(r)
        return r.json() if r.content else None
