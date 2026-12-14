"""Tickets: anyone signed in can report a problem or ask for something; admins triage; Slack is told.

  config.py   the priority schemes, ticket types and statuses
  service.py  the rules (who may see or change what) and the storage
  notify.py   the Slack posts
  router.py   the /tickets routes
"""
