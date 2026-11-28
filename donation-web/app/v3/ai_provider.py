"""Donation AI provider wiring (G3-03).

Default is the G2 service (V3AIService). Without GROQ_API_KEY / AI_VISION_MODEL it returns UNAVAILABLE,
so the flow goes to Admin review and never auto-passes. Tests override get_donation_ai with a fake.
"""
from app.v3.contracts import Assessment


class UnavailableAI:
    provider = 'none'
    model = ''

    def assess_donation(self, form, image_paths):
        return Assessment(status='UNAVAILABLE', summary='AI provider not configured', flags=[])


def get_donation_ai():
    from app.v3.ai_service import V3AIService  # local import: avoids an import cycle at module load
    return V3AIService()
