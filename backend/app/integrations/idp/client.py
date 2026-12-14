"""Default IDP entry point is fail-closed until customer contract verification.

Operations/transport are reusable through controlled dependency injection in tests.
No runtime route or Worker may instantiate a live operation at this stage.
"""
from __future__ import annotations
from app.core.settings import get_platform_config


class IDPIntegrationUnavailable(RuntimeError):
    pass


def require_verified_live_integration() -> None:
    security = get_platform_config()["security"]
    if security.get("verify_tls") is not True:
        raise IDPIntegrationUnavailable("TLS verification cannot be disabled")
    if security.get("idp_api_enabled") is not True:
        raise IDPIntegrationUnavailable("IDP integration disabled in platform.yaml")
    raise IDPIntegrationUnavailable(
        "Real IDP upload/export contracts not approved: live calls remain disabled"
    )


class IDPClient:
    def upload(self, *args, **kwargs):
        require_verified_live_integration()

    def poll_cases(self, *args, **kwargs):
        require_verified_live_integration()

    def export_result(self, *args, **kwargs):
        require_verified_live_integration()

    def export_preprocessed(self, *args, **kwargs):
        require_verified_live_integration()
