"""BAI (b.ai) provider profile.

BAI — b.ai, an OpenAI-compatible multi-model API gateway.
Model IDs are the official names exposed by the gateway
(e.g. deepseek-v4-flash, deepseek-v4-flash-vision-exp, hy3, mimo-v2.5).
Note: this endpoint is behind Cloudflare and may require a proxy
from mainland China (e.g. HTTPS_PROXY).
"""

from hermes_cli import __version__ as _HERMES_VERSION
from providers import register_provider
from providers.base import ProviderProfile

bai = ProviderProfile(
    name="bai",
    aliases=("bai-api",),
    display_name="BAI",
    description="BAI (b.ai) — OpenAI-compatible multi-model gateway",
    signup_url="https://b.ai/",
    env_vars=("BAI_API_KEY", "BAI_BASE_URL"),
    base_url="https://api.b.ai/v1",
    auth_type="api_key",
    default_headers={"User-Agent": f"HermesAgent/{_HERMES_VERSION}"},
    default_aux_model="deepseek-v4-flash",
    fallback_models=(
        "deepseek-v4-flash",
        "deepseek-v4-flash-vision-exp",
        "hy3",
        "mimo-v2.5",
    ),
)

register_provider(bai)
