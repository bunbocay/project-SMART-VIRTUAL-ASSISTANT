"""Donation AI provider wiring (G3-03).

No real provider exists in this repo yet (G2 owns the Groq call). Until G2 merges, the default
returns UNAVAILABLE, so the flow goes to Admin review and never auto-passes. Tests override
get_donation_ai with a fake. When G2 lands, replace get_donation_ai, keep the same port.
"""
from app.v3.contracts import Assessment


class UnavailableAI:
    provider = 'none'
    model = ''

    def assess_donation(self, form, image_paths):
        return Assessment(status='UNAVAILABLE', summary='AI provider not configured', flags=[])


def get_donation_ai():
    return UnavailableAI()
